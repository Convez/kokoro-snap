#!/usr/bin/env python3
"""Tests for chunked request bodies, POST /v1/audio/speech/stream and the WebSocket endpoint.
Usage: python3 tools/test-input-streaming.py [host:port]   (standard library only)"""
import base64, http.client, json, os, socket, struct, sys, time

HP = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1:18372"
host, port = HP.split(":"); port = int(port)
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        fails.append(name)


def pcm_secs(b, header=0):
    return (len(b) - header) / 2 / 24000


def chunked(path, pieces, headers=None, delay=0.0):
    """POST with a chunked request body. The response is read in a thread while the body is still being sent,
    so first_byte is the time until the first response byte, measured from the start of the request.
    Returns (status, headers, body, first_byte_time)."""
    import threading
    c = http.client.HTTPConnection(host, port, timeout=60)
    c.putrequest("POST", path); c.putheader("Transfer-Encoding", "chunked")
    for k, v in (headers or {}).items():
        c.putheader(k, v)
    c.endheaders()
    t = time.time(); out = {"first": None, "body": b"", "status": None, "headers": {}}

    def reader():
        r = c.getresponse(); out["status"] = r.status; out["headers"] = dict(r.getheaders())
        while True:
            d = r.read1(65536)
            if not d:
                break
            out["first"] = out["first"] or time.time() - t
            out["body"] += d
    th = threading.Thread(target=reader); th.start()
    for p in pieces:
        c.send(b"%x\r\n" % len(p) + p + b"\r\n")
        if delay:
            time.sleep(delay)
    c.send(b"0\r\n\r\n")
    th.join()
    return out["status"], out["headers"], out["body"], out["first"]


# 1. chunked request body, JSON split over several chunks (mid-token)
j = json.dumps({"input": "Chunked request body test.", "response_format": "pcm"}).encode()
st, h, body, _ = chunked("/v1/audio/speech", [j[:7], j[7:20], j[20:]], {"Content-Type": "application/json"})
check("chunked JSON body -> audio", st == 200 and pcm_secs(body) > 1.0, f"http={st} {pcm_secs(body):.2f}s")
st, h, body, _ = chunked("/v1/audio/speech", [b'{"input": "x", '], {"Content-Type": "application/json"})
check("chunked truncated JSON -> 400", st == 400, f"http={st}")
st, h, body, _ = chunked("/v1/audio/speech", [b'[1,2]'], {"Content-Type": "application/json"})
check("JSON that is not an object -> 400", st == 400, f"http={st}")

# 2. plain text, chunked, trickled with gaps: audio for sentence 1 must arrive before the request ends
pieces = [b"First sentence here. ", b"Second one is ", b"a bit longer. ", b"Third and last."]
st, h, body, first = chunked("/v1/audio/speech/stream?response_format=pcm", pieces, {"Content-Type": "text/plain"}, delay=1.0)
total = pcm_secs(body)
check("text stream -> audio", st == 200 and total > 3.0, f"http={st} {total:.2f}s of audio")
check("text stream: first audio arrives before the input ends (input takes ~4 s)", first is not None and first < 3.0,
      f"first byte after {first:.2f}s" if first else "no data")
check("text stream: response is chunked", "chunked" in h.get("Transfer-Encoding", "").lower())
st, h, body, _ = chunked("/v1/audio/speech/stream", [b"Hello there. ", b"Second."], {"Content-Type": "text/plain"})
check("text stream wav has header", body[:4] == b"RIFF" and body[8:12] == b"WAVE", f"{len(body)} bytes")
# multi-byte utf-8 split across chunks
txt = "Le petit chat dort. Il est très fatigué.".encode(); cut = txt.index("è".encode()[:1]) + 1
st, h, body, _ = chunked("/v1/audio/speech/stream?voice=ff_siwis&response_format=pcm", [txt[:cut], txt[cut:]])
check("utf-8 character split across chunks", st == 200 and pcm_secs(body) > 1.5, f"{pcm_secs(body):.2f}s")
# Content-Length body also works on the stream endpoint
c = http.client.HTTPConnection(host, port, timeout=60); c.request("POST", "/v1/audio/speech/stream?response_format=pcm", body=b"One. Two. Three.")
r = c.getresponse(); b = r.read(); check("text stream with Content-Length", r.status == 200 and pcm_secs(b) > 1.0, f"{pcm_secs(b):.2f}s")
# bad query options -> 400 before streaming
for q, name in [("voice=nope", "bad voice"), ("speed=9", "bad speed"), ("response_format=mp3", "bad format")]:
    c = http.client.HTTPConnection(host, port, timeout=30); c.request("POST", f"/v1/audio/speech/stream?{q}", body=b"x"); r = c.getresponse(); r.read()
    check(f"text stream {name} -> 400", r.status == 400, f"http={r.status}")
# empty body: valid stream with no audio
st, h, body, _ = chunked("/v1/audio/speech/stream?response_format=pcm", [])
check("text stream empty body -> 200, no audio", st == 200 and len(body) == 0, f"http={st} {len(body)} bytes")
# punctuation-only / no sentence end (flush at end of input)
st, h, body, _ = chunked("/v1/audio/speech/stream?response_format=pcm", [b"no final punctuation here"])
check("text without end mark is spoken at end of input", st == 200 and pcm_secs(body) > 0.8, f"{pcm_secs(body):.2f}s")


# 3. WebSocket
def ws_connect(path):
    s = socket.create_connection((host, port), timeout=60); key = base64.b64encode(os.urandom(16)).decode()
    s.sendall((f"GET {path} HTTP/1.1\r\nHost: {HP}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        d = s.recv(4096)
        if not d:
            break
        buf += d
    head, _, rest = buf.partition(b"\r\n\r\n"); return s, head.decode(), rest


def ws_frame(op, payload, mask=True):
    n = len(payload); b0 = bytes([0x80 | op]); mk = os.urandom(4) if mask else b""
    ln = bytes([(0x80 if mask else 0) | n]) if n < 126 else bytes([(0x80 if mask else 0) | 126]) + struct.pack(">H", n)
    data = bytes(x ^ mk[i % 4] for i, x in enumerate(payload)) if mask else payload
    return b0 + ln + mk + data


class Reader:
    def __init__(self, s, rest): self.s, self.buf = s, rest
    def need(self, n):
        while len(self.buf) < n:
            d = self.s.recv(65536)
            if not d: raise EOFError
            self.buf += d
        out, self.buf = self.buf[:n], self.buf[n:]; return out
    def frame(self):
        h = self.need(2); op, n = h[0] & 0xF, h[1] & 0x7F
        if n == 126: n = struct.unpack(">H", self.need(2))[0]
        elif n == 127: n = struct.unpack(">Q", self.need(8))[0]
        return op, self.need(n)


s, head, rest = ws_connect("/v1/audio/speech/ws?voice=af_heart")
check("ws handshake 101", head.startswith("HTTP/1.1 101") and "Sec-WebSocket-Accept" in head, head.splitlines()[0])
rd = Reader(s, rest); op, p = rd.frame(); ready = json.loads(p)
check("ws ready message", op == 1 and ready.get("type") == "ready" and ready.get("sample_rate") == 24000, str(ready))
t0 = time.time(); s.sendall(ws_frame(1, json.dumps({"type": "text", "text": "First sentence over the socket. Second sentence "}).encode()))
audio, first = b"", None
s.settimeout(20)
op, p = rd.frame(); first = time.time() - t0
check("ws: audio frame arrives after the first complete sentence", op == 2 and len(p) > 10000, f"{first:.2f}s, {len(p)} bytes")
audio += p
s.sendall(ws_frame(1, json.dumps({"type": "text", "text": "continues here. "}).encode()))
s.sendall(ws_frame(1, json.dumps({"type": "config", "voice": "bm_george", "speed": 1.2}).encode()))
s.sendall(ws_frame(1, json.dumps({"type": "text", "text": "Now a different voice."}).encode()))
s.sendall(ws_frame(1, json.dumps({"type": "end"}).encode()))
msgs, closed = [], False
while True:
    try: op, p = rd.frame()
    except (EOFError, socket.timeout): break
    if op == 2: audio += p
    elif op == 1: msgs.append(json.loads(p)["type"])
    elif op == 8: closed = True; break
check("ws: config acknowledged, done, close frame", "config" in msgs and "done" in msgs and closed, str(msgs))
check("ws: total audio", pcm_secs(audio) > 4.0, f"{pcm_secs(audio):.2f}s")
s.close()

s, head, rest = ws_connect("/v1/audio/speech/ws"); rd = Reader(s, rest); rd.frame()
s.sendall(ws_frame(9, b"hi")); op, p = rd.frame(); check("ws ping -> pong", op == 10 and p == b"hi")
s.sendall(ws_frame(1, b"not json")); op, p = rd.frame(); check("ws invalid JSON -> error message, connection stays", op == 1 and json.loads(p)["type"] == "error")
s.sendall(ws_frame(1, json.dumps({"type": "config", "voice": "nope"}).encode())); op, p = rd.frame(); check("ws bad voice -> error message", json.loads(p)["type"] == "error")
s.sendall(ws_frame(1, json.dumps({"type": "bogus"}).encode())); op, p = rd.frame(); check("ws unknown type -> error message", json.loads(p)["type"] == "error")
s.sendall(ws_frame(1, json.dumps({"type": "text", "text": "Flushed without a final mark"}).encode()))
s.sendall(ws_frame(1, json.dumps({"type": "flush"}).encode())); got_audio = False
while True:
    op, p = rd.frame()
    if op == 2: got_audio = True
    if op == 1 and json.loads(p)["type"] == "flushed": break
check("ws flush speaks the buffered text", got_audio)
s.sendall(ws_frame(1, b'{"type":"end"}', mask=False)); 
try:
    op, p = rd.frame(); check("ws unmasked client frame -> close 1002", op == 8 and struct.unpack(">H", p[:2])[0] == 1002, f"op={op}")
except Exception as e:
    check("ws unmasked client frame -> close", True, f"connection ended: {type(e).__name__}")
s.close()
s, head, rest = ws_connect("/v1/audio/speech/ws?voice=nope"); check("ws bad voice query -> 400, no upgrade", head.startswith("HTTP/1.1 400"), head.splitlines()[0]); s.close()
c = http.client.HTTPConnection(host, port, timeout=10); c.request("GET", "/v1/audio/speech/ws"); r = c.getresponse(); r.read()
check("plain GET to ws path -> 400", r.status == 400, f"http={r.status}")

# 3b. OpenAI stream_format "sse"
def sse(body_obj):
    c = http.client.HTTPConnection(host, port, timeout=60)
    c.request("POST", "/v1/audio/speech", body=json.dumps(body_obj), headers={"Content-Type": "application/json"})
    r = c.getresponse(); t = time.time(); first = None; raw = b""
    while True:
        d = r.read1(65536)
        if not d: break
        first = first or time.time() - t; raw += d
    return r, raw, first


r, raw, first = sse({"model": "kokoro-82m", "input": "First sentence here. Second sentence follows. A third.", "voice": "af_heart",
                     "response_format": "pcm", "stream_format": "sse"})
evs = [json.loads(l[6:]) for l in raw.decode().split("\n\n") if l.startswith("data: ")]
aud = b"".join(base64.b64decode(e["audio"]) for e in evs if e["type"] == "speech.audio.delta")
check("sse: content-type text/event-stream", r.status == 200 and r.getheader("Content-Type") == "text/event-stream", r.getheader("Content-Type"))
check("sse: delta events then one done event", len(evs) >= 3 and evs[-1]["type"] == "speech.audio.done" and
      all(e["type"] == "speech.audio.delta" for e in evs[:-1]), str([e["type"] for e in evs]))
check("sse: done event has required usage ints", set(evs[-1]["usage"]) == {"input_tokens", "output_tokens", "total_tokens"} and
      all(isinstance(v, int) for v in evs[-1]["usage"].values()), str(evs[-1]["usage"]))
check("sse: decoded audio", pcm_secs(aud) > 2.0, f"{pcm_secs(aud):.2f}s")
r, raw, _ = sse({"input": "Hello there. Again.", "voice": "af_heart", "response_format": "wav", "stream_format": "sse"})
evs = [json.loads(l[6:]) for l in raw.decode().split("\n\n") if l.startswith("data: ")]
aud = b"".join(base64.b64decode(e["audio"]) for e in evs if e["type"] == "speech.audio.delta")
check("sse: wav format starts with RIFF header", aud[:4] == b"RIFF" and aud[8:12] == b"WAVE")
r, raw, _ = sse({"input": "x", "stream_format": "bogus"}); check("bad stream_format -> 400", r.status == 400, f"http={r.status}")
r, raw, _ = sse({"input": "Hello there.", "voice": {"id": "bf_emma"}, "response_format": "pcm", "stream_format": "audio"})
check("voice object {\"id\": ...} accepted, stream_format audio streams", r.status == 200 and len(raw) > 10000, f"{len(raw)} bytes")
r, raw, _ = sse({"input": "Hello there.", "voice": {"id": "nope"}}); check("voice object with unknown id -> 400", r.status == 400)
r, raw, _ = sse({"input": "Hello there.", "voice": 5}); check("non-string voice -> 400", r.status == 400)

r, raw, _ = sse({"input": "One. Two.", "stream": True, "response_format": "pcm"})
check("legacy \"stream\": true is ignored (plain non-chunked response)", r.status == 200 and r.getheader("Content-Length") is not None
      and "chunked" not in (r.getheader("Transfer-Encoding") or ""), f"Content-Length={r.getheader('Content-Length')}")

# 4. regressions
c = http.client.HTTPConnection(host, port, timeout=60); c.request("POST", "/v1/audio/speech", body=json.dumps({"input": "Plain request."}), headers={"Content-Type": "application/json"})
r = c.getresponse(); b = r.read(); check("regression: normal JSON request -> wav", r.status == 200 and b[:4] == b"RIFF", f"{len(b)} bytes")
c.request("POST", "/v1/audio/speech", body=json.dumps({"input": "One. Two. Three.", "stream_format": "audio", "response_format": "pcm"}), headers={"Content-Type": "application/json"})
r = c.getresponse(); b = r.read(); check("regression: stream_format=audio on same keep-alive connection", r.status == 200 and pcm_secs(b) > 1.0, f"{pcm_secs(b):.2f}s")
c.request("GET", "/v1/voices"); r = c.getresponse(); d = json.loads(r.read()); check("regression: GET /v1/voices on same connection", r.status == 200 and len(d["data"]) == 54)
print(f"\n{len(fails)} failure(s)" if fails else "\nall passed"); sys.exit(1 if fails else 0)
