#!/usr/bin/env python3
"""Minimal OpenAI-compatible TTS adapter for Kokoro-82M (kokoro-onnx).

POST /v1/audio/speech         {model, input, voice, response_format, speed, stream_format: "audio"|"sse"}  (OpenAI shape)
                              Body may be Content-Length or chunked (Kokoro extension).
POST /v1/audio/speech/stream  text/plain body streamed in (chunked); ?voice=&speed=&response_format=; audio streams out
GET  /v1/audio/speech/ws      WebSocket: JSON text messages in, binary pcm frames out
GET  /v1/models
GET  /v1/voices
GET  /v1/languages
GET  /health
"""
import argparse
import base64
import codecs
import hashlib
import json
import re
import struct
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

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


class SentenceBuffer:
    """Collects text as it arrives and hands back complete sentences, so synthesis can start early.

    A sentence ends at . ! ? or an ellipsis followed by whitespace, at CJK end marks, or at a newline.
    The tail without an end mark stays buffered until more text arrives or flush() is called.
    """
    _END = re.compile(r"(?<=[.!?\u2026])\s+|(?<=[\u3002\uff01\uff1f])|\n+")

    def __init__(self, max_chars=600):
        self.buf = ""
        self.max_chars = max_chars

    def feed(self, text):
        self.buf += text
        parts = self._END.split(self.buf)
        self.buf = parts.pop()
        out = [p.strip() for p in parts if p.strip()]
        if len(self.buf) > self.max_chars:  # no sentence end for a long time: cut on commas
            out += split_sentences(self.buf)
            self.buf = ""
        return out

    def flush(self):
        rest, self.buf = self.buf.strip(), ""
        return split_sentences(rest) if rest else []


def resolve_opts(app, voice, speed, fmt, lang, formats=FORMATS):
    """Validate request options. Returns (opts, None) or (None, error message)."""
    if isinstance(voice, dict):  # OpenAI custom voice reference: {"id": "..."}
        voice = voice.get("id")
    voice = voice or app.default_voice
    if not isinstance(voice, str) or voice not in app.voices:
        return None, f"unknown voice '{voice}'"
    if fmt not in formats:
        return None, f"unsupported response_format '{fmt}', use one of {sorted(formats)}"
    try:
        speed = float(speed)
    except (TypeError, ValueError):
        return None, "invalid speed"
    if not 0.5 <= speed <= 2.0:
        return None, "speed must be between 0.5 and 2.0"
    return {"voice": voice, "speed": speed, "fmt": fmt, "lang": lang or LANGS.get(voice[0], "en-us")}, None


# --- minimal WebSocket (RFC 6455) server side, standard library only
WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WS_MAX_MESSAGE = 1 << 20


class WSClosed(Exception):
    pass


def ws_send(wfile, op, payload=b""):
    n = len(payload)
    hdr = bytes([0x80 | op])
    hdr += bytes([n]) if n < 126 else (b"\x7e" + struct.pack(">H", n) if n < 65536 else b"\x7f" + struct.pack(">Q", n))
    wfile.write(hdr + payload)
    wfile.flush()


def ws_recv(rfile, wfile):
    """Return (opcode, payload) of the next complete text/binary message. Answers ping, ends on close."""
    msg, first = b"", None
    while True:
        h = rfile.read(2)
        if len(h) < 2:
            raise WSClosed
        fin, op, masked, n = h[0] & 0x80, h[0] & 0x0F, h[1] & 0x80, h[1] & 0x7F
        if n == 126:
            n = struct.unpack(">H", rfile.read(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", rfile.read(8))[0]
        if not masked or n > WS_MAX_MESSAGE:  # clients must mask (RFC 6455 5.1)
            ws_send(wfile, 0x8, struct.pack(">H", 1002 if not masked else 1009))
            raise WSClosed
        mask = rfile.read(4)
        data = rfile.read(n)
        if len(data) < n:
            raise WSClosed
        if n:
            m = (mask * (n // 4 + 1))[:n]
            data = (int.from_bytes(data, "big") ^ int.from_bytes(m, "big")).to_bytes(n, "big")
        if op == 0x8:
            ws_send(wfile, 0x8, data[:2])
            raise WSClosed
        if op == 0x9:
            ws_send(wfile, 0xA, data)
            continue
        if op == 0xA:
            continue
        if op in (1, 2):
            first, msg = op, data
        elif op == 0:
            msg += data
        if len(msg) > WS_MAX_MESSAGE:
            ws_send(wfile, 0x8, struct.pack(">H", 1009))
            raise WSClosed
        if fin:
            return first, msg


class Synth:
    """Synthesizes sentences one by one, putting a short pause between them."""
    pause = np.zeros(int(SR * 0.25), dtype=np.float32)

    def __init__(self, app, opts):
        self.app, self.opts, self.spoke = app, opts, False

    def run(self, sentences):
        for sent in sentences:
            try:
                a, _ = self.app.k.create(sent, voice=self.opts["voice"], speed=self.opts["speed"], lang=self.opts["lang"])
            except ValueError:
                continue  # nothing to say in this fragment (punctuation only)
            if self.spoke:
                yield pcm16(self.pause)
            self.spoke = True
            yield pcm16(a)


class App:
    def __init__(self, a):
        self.k = Kokoro(a.model_file, a.voices_file)
        # np.load() of an .npz is lazy and every lookup reads through one shared zip file handle. The server is
        # threaded, so parallel requests raced on it ("BadZipFile: Overlapped entries"). Read every voice once, up front.
        npz = self.k.voices
        self.k.voices = {name: np.array(npz[name]) for name in npz.files}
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
            if urlsplit(self.path).path == "/v1/audio/speech/ws":
                return self._ws()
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

        # ---- request body helpers (Content-Length and chunked)
        def _is_chunked(self):
            return "chunked" in self.headers.get("Transfer-Encoding", "").lower()

        def _chunks(self):
            """Yield the pieces of a chunked request body as they arrive."""
            while True:
                line = self.rfile.readline(65537)
                if not line:
                    raise ValueError("unexpected end of chunked body")
                try:
                    size = int(line.split(b";")[0].strip() or b"0", 16)
                except ValueError:
                    raise ValueError("bad chunk size")
                if size == 0:
                    while self.rfile.readline(65537) not in (b"\r\n", b"\n", b""):
                        pass  # trailers
                    return
                data = self.rfile.read(size)
                if len(data) < size:
                    raise ValueError("truncated chunk")
                self.rfile.readline(3)  # CRLF after the chunk
                yield data

        def _pieces(self):
            """Request body as an iterator of byte pieces, chunked or fixed length."""
            if self._is_chunked():
                yield from self._chunks()
                return
            left = int(self.headers.get("Content-Length", 0) or 0)
            while left > 0:
                data = self.rfile.read(min(4096, left))
                if not data:
                    raise ValueError("truncated body")
                left -= len(data)
                yield data

        def _read_body(self, limit=1 << 20):
            out, n = [], 0
            for piece in self._pieces():
                n += len(piece)
                if n > limit:
                    raise ValueError("request body too large")
                out.append(piece)
            return b"".join(out)

        def _wchunk(self, b):
            if b:
                self.wfile.write(b"%x\r\n" % len(b) + b + b"\r\n")
                self.wfile.flush()

        # ---- POST /v1/audio/speech (JSON in, audio out; audio optionally streamed)
        def do_POST(self):
            path = urlsplit(self.path).path
            if path == "/v1/audio/speech/stream":
                return self._text_stream()
            if path != "/v1/audio/speech":
                return self._err(404, "not found")
            try:
                req = json.loads(self._read_body() or b"{}")
                if not isinstance(req, dict):
                    raise ValueError("not an object")
            except ValueError:
                self.close_connection = True
                return self._err(400, "invalid JSON")
            text = req.get("input")
            if not isinstance(text, str) or not text.strip():
                return self._err(400, "'input' is required")
            opts, err = resolve_opts(app, req.get("voice"), req.get("speed", 1.0), req.get("response_format", "wav"),
                                     req.get("lang"))
            if err:
                return self._err(400, err)
            sf = req.get("stream_format")
            if sf not in (None, "audio", "sse"):
                return self._err(400, "stream_format must be 'audio' or 'sse'")
            if sf in ("sse", "audio"):
                return self._stream(text, opts, sse=(sf == "sse"))
            try:
                audio, _ = app.k.create(text, voice=opts["voice"], speed=opts["speed"], lang=opts["lang"])
            except ValueError as e:
                return self._err(400, str(e))
            pcm = pcm16(audio)
            body = (wav_header(len(pcm)) + pcm) if opts["fmt"] == "wav" else pcm
            self.send_response(200)
            self.send_header("Content-Type", FORMATS[opts["fmt"]])
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _stream_headers(self, fmt):
            self.send_response(200)
            self.send_header("Content-Type", FORMATS[fmt])
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if fmt == "wav":
                self._wchunk(wav_header())  # unknown length -> max size, players cope

        def _stream(self, text, opts, sse=False):
            # Chunked response: one HTTP chunk per synthesized sentence.
            # sse=True follows OpenAI's stream_format "sse": text/event-stream with speech.audio.delta
            # events (base64 audio in response_format) and a final speech.audio.done event.
            try:
                app.k._prepare(text, opts["voice"], opts["speed"], opts["lang"], False, 0.25, 0.1)  # validate first
            except ValueError as e:
                return self._err(400, str(e))
            if not sse:
                self._stream_headers(opts["fmt"])
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

            def event(obj):
                self._wchunk(b"data: " + json.dumps(obj).encode() + b"\n\n")
            try:
                if sse and opts["fmt"] == "wav":
                    event({"type": "speech.audio.delta", "audio": base64.b64encode(wav_header()).decode()})
                for b in Synth(app, opts).run(split_sentences(text)):
                    if sse:
                        event({"type": "speech.audio.delta", "audio": base64.b64encode(b).decode()})
                    else:
                        self._wchunk(b)
                if sse:
                    # Kokoro does not meter tokens; the usage fields are required by the OpenAI schema.
                    n = len(text.split())
                    event({"type": "speech.audio.done", "usage": {"input_tokens": n, "output_tokens": 0, "total_tokens": n}})
            except (BrokenPipeError, ConnectionResetError):
                return
            self.wfile.write(b"0\r\n\r\n")

        # ---- POST /v1/audio/speech/stream (text streamed in, audio streamed out)
        def _text_stream(self):
            q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            opts, err = resolve_opts(app, q.get("voice"), q.get("speed", 1.0), q.get("response_format", "wav"),
                                     q.get("lang"))
            if err:
                self.close_connection = True  # the request body is not read
                return self._err(400, err)
            self._stream_headers(opts["fmt"])  # headers go out before any input is read
            synth, sb = Synth(app, opts), SentenceBuffer()
            dec = codecs.getincrementaldecoder("utf-8")("replace")
            try:
                for piece in self._pieces():
                    for b in synth.run(sb.feed(dec.decode(piece))):
                        self._wchunk(b)
                for b in synth.run(sb.feed(dec.decode(b"", final=True)) + sb.flush()):
                    self._wchunk(b)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
                return
            except ValueError as e:  # malformed request body: too late for a status code, end the stream
                sys.stderr.write("text stream aborted: %s\n" % e)
                self.close_connection = True
            self.wfile.write(b"0\r\n\r\n")

        # ---- GET /v1/audio/speech/ws (WebSocket)
        def _ws(self):
            key = self.headers.get("Sec-WebSocket-Key")
            if (self.headers.get("Upgrade", "").lower() != "websocket"
                    or "upgrade" not in self.headers.get("Connection", "").lower()
                    or not key or self.headers.get("Sec-WebSocket-Version") != "13"):
                return self._err(400, "WebSocket upgrade required (Upgrade: websocket, Sec-WebSocket-Version: 13)")
            q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            opts, err = resolve_opts(app, q.get("voice"), q.get("speed", 1.0), "pcm", q.get("lang"))
            if err:
                return self._err(400, err)
            accept = base64.b64encode(hashlib.sha1(key.encode() + WS_GUID).digest()).decode()
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept)
            self.end_headers()
            self.close_connection = True

            def jsend(obj):
                ws_send(self.wfile, 0x1, json.dumps(obj).encode())

            def speak(synth, sentences):
                for b in synth.run(sentences):
                    ws_send(self.wfile, 0x2, b)

            synth, sb = Synth(app, opts), SentenceBuffer()
            try:
                jsend({"type": "ready", "format": "pcm_s16le", "sample_rate": SR, "channels": 1, "voice": opts["voice"]})
                while True:
                    op, payload = ws_recv(self.rfile, self.wfile)
                    if op != 1:
                        jsend({"type": "error", "message": "send JSON text messages; binary is not accepted"})
                        continue
                    try:
                        msg = json.loads(payload)
                        kind = msg["type"]
                    except (ValueError, KeyError, TypeError):
                        jsend({"type": "error", "message": "messages are JSON objects with a 'type'"})
                        continue
                    if kind == "config":
                        new, err = resolve_opts(app, msg.get("voice") or opts["voice"], msg.get("speed", opts["speed"]),
                                                "pcm", msg.get("lang"))
                        if err:
                            jsend({"type": "error", "message": err})
                            continue
                        opts = new
                        synth.opts = opts
                        jsend({"type": "config", "voice": opts["voice"], "speed": opts["speed"]})
                    elif kind == "text":
                        if not isinstance(msg.get("text"), str):
                            jsend({"type": "error", "message": "'text' must be a string"})
                            continue
                        speak(synth, sb.feed(msg["text"]))
                    elif kind == "flush":
                        speak(synth, sb.flush())
                        jsend({"type": "flushed"})
                    elif kind == "end":
                        speak(synth, sb.flush())
                        jsend({"type": "done"})
                        ws_send(self.wfile, 0x8, struct.pack(">H", 1000))
                        return
                    else:
                        jsend({"type": "error", "message": f"unknown type '{kind}'"})
            except (WSClosed, BrokenPipeError, ConnectionResetError, OSError):
                return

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
