#!/usr/bin/env python3
"""Minimal OpenAI-compatible TTS adapter for Kokoro-82M (kokoro-onnx).

POST /v1/audio/speech  {model, input, voice, response_format, speed, stream}
GET  /v1/models
GET  /v1/voices
GET  /v1/languages
GET  /health
"""
import argparse
import asyncio
import io
import json
import re
import struct
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
from kokoro_onnx import Kokoro

SR = 24000
FORMATS = {"wav": "audio/wav", "pcm": "audio/L16;rate=24000"}
LANG_NAMES = {"a": "English (US)", "b": "English (GB)", "e": "Spanish", "f": "French", "h": "Hindi", "i": "Italian",
              "j": "Japanese", "p": "Portuguese (BR)", "z": "Chinese (Mandarin)"}
UNSUPPORTED = {"j", "z"}  # see README: needs misaki, not shipped
# Status comes from the 2026-11-25 smoke tests (one phrase per language), see README.
LANG_STATUS = {"a": "good", "b": "good", "e": "good", "f": "good", "h": "acceptable", "i": "good", "p": "good",
               "j": "unsupported", "z": "unsupported"}
LANGS = {"a": "en-us", "b": "en-gb", "e": "es", "f": "fr-fr", "h": "hi", "i": "it", "j": "ja", "p": "pt-br", "z": "cmn"}


def split_sentences(text, max_chars=300):
    """Split on sentence end marks (latin and CJK) so streaming can start after the first sentence."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?\u3002\uff01\uff1f\u2026])\s+|\n+", text) if p.strip()]
    out = []
    for p in parts:  # re-split very long sentences on commas/semicolons
        while len(p) > max_chars:
            cut = max(p.rfind(c, 0, max_chars) for c in ",;:")
            cut = cut if cut > 0 else max_chars
            out.append(p[:cut + 1].strip()); p = p[cut + 1:].strip()
        if p:
            out.append(p)
    return out


def pcm16(a):
    return (np.clip(a, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def wav_header(n=0xFFFFFFFF - 36):
    return (b"RIFF" + struct.pack("<I", min(n + 36, 0xFFFFFFFF)) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, 1, SR, SR * 2, 2, 16) + b"data" + struct.pack("<I", min(n, 0xFFFFFFFF)))


class App:
    def __init__(self, a):
        self.k = Kokoro(a.model_file, a.voices_file)
        self.voices = self.k.get_voices()
        self.name = a.model_name
        self.default_voice = a.default_voice


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

        def _json(self, code, obj):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _err(self, code, msg):
            self._json(code, {"error": {"message": msg, "type": "invalid_request_error"}})

        def do_GET(self):
            if self.path in ("/health", "/v1/health"):
                return self._json(200, {"status": "ok"})
            if self.path == "/v1/languages":
                langs = []
                for pre in sorted({v[0] for v in app.voices}):
                    vs = [v for v in app.voices if v[0] == pre]
                    langs.append({"id": LANGS.get(pre, pre), "name": LANG_NAMES.get(pre, "unknown"), "voice_prefix": pre,
                                  "status": LANG_STATUS.get(pre, "untested"), "supported": pre not in UNSUPPORTED,
                                  "voice_count": len(vs), "voices": vs})
                return self._json(200, {"object": "list", "data": langs})
            if self.path == "/v1/voices":
                data = [{"id": v, "language": LANG_NAMES.get(v[0], "unknown"),
                         "gender": {"f": "female", "m": "male"}.get(v[1:2], "unknown"),
                         "supported": v[0] not in UNSUPPORTED, "default": v == app.default_voice}
                        for v in app.voices]
                return self._json(200, {"object": "list", "data": data})
            if self.path == "/v1/models":
                return self._json(200, {"object": "list", "data": [
                    {"id": app.name, "object": "model", "owned_by": "hexgrad"}]})
            self._err(404, "not found")

        def do_POST(self):
            if self.path != "/v1/audio/speech":
                return self._err(404, "not found")
            try:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            except ValueError:
                return self._err(400, "invalid JSON")
            text = req.get("input")
            if not isinstance(text, str) or not text.strip():
                return self._err(400, "'input' is required")
            voice = req.get("voice") or app.default_voice
            if voice not in app.voices:
                return self._err(400, f"unknown voice '{voice}'")
            fmt = req.get("response_format", "wav")
            if fmt not in FORMATS:
                return self._err(400, f"unsupported response_format '{fmt}', use one of {sorted(FORMATS)}")
            try:
                speed = float(req.get("speed", 1.0))
            except (TypeError, ValueError):
                return self._err(400, "invalid speed")
            if not 0.5 <= speed <= 2.0:
                return self._err(400, "speed must be between 0.5 and 2.0")
            lang = req.get("lang") or LANGS.get(voice[0], "en-us")
            if req.get("stream") or req.get("stream_format") == "audio":
                return self._stream(text, voice, speed, lang, fmt)
            try:
                audio, _ = app.k.create(text, voice=voice, speed=speed, lang=lang)
            except ValueError as e:
                return self._err(400, str(e))
            pcm = pcm16(audio)
            body = (wav_header(len(pcm)) + pcm) if fmt == "wav" else pcm
            self.send_response(200)
            self.send_header("Content-Type", FORMATS[fmt])
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _stream(self, text, voice, speed, lang, fmt):
            # Chunked transfer: one HTTP chunk per synthesized sentence batch.
            try:
                app.k._prepare(text, voice, speed, lang, False, 0.25, 0.1)  # validate before headers
            except ValueError as e:
                return self._err(400, str(e))
            self.send_response(200)
            self.send_header("Content-Type", FORMATS[fmt])
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()

            def chunk(b):
                if b:
                    self.wfile.write(b"%x\r\n" % len(b) + b + b"\r\n")
                    self.wfile.flush()

            def run():
                if fmt == "wav":
                    chunk(wav_header())  # unknown length -> max size, players cope
                pause = np.zeros(int(SR * 0.25), dtype=np.float32)
                sentences = split_sentences(text)
                for i, sent in enumerate(sentences):
                    try:
                        a, _ = app.k.create(sent, voice=voice, speed=speed, lang=lang)
                    except ValueError:
                        continue  # nothing to say in this fragment (punctuation only)
                    chunk(pcm16(a))
                    if i < len(sentences) - 1:
                        chunk(pcm16(pause))
            try:
                run()
            except (BrokenPipeError, ConnectionResetError):
                return
            self.wfile.write(b"0\r\n\r\n")

    return H


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model-file", required=True)
    p.add_argument("--voices-file", required=True)
    p.add_argument("--model-name", default="kokoro-82m")
    p.add_argument("--default-voice", default="af_heart")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=18372)
    a = p.parse_args()
    app = App(a)
    print(f"kokoro-adapter: {len(app.voices)} voices, listening on {a.host}:{a.port}", flush=True)
    ThreadingHTTPServer((a.host, a.port), make_handler(app)).serve_forever()


if __name__ == "__main__":
    main()
