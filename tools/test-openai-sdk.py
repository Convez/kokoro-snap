#!/usr/bin/env python3
"""Tests of the OpenAI-compatible API through the official `openai` Python SDK.
Usage: uv run --no-project --python 3.12 --with openai python tools/test-openai-sdk.py [base_url]
Default base_url: http://127.0.0.1:18372/v1"""
import asyncio, base64, io, json, sys, wave

import openai
from openai import AsyncOpenAI, BadRequestError, NotFoundError, OpenAI

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:18372/v1"
c = OpenAI(base_url=BASE, api_key="unused", max_retries=0)
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        fails.append(name)


def wav_info(b):
    with wave.open(io.BytesIO(b)) as w:
        return w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes() / w.getframerate()


def raises(fn, exc):
    try:
        fn()
    except exc as e:
        return e
    except Exception as e:  # noqa: BLE001
        return f"wrong exception {type(e).__name__}: {e}"
    return None


print(f"openai SDK {openai.__version__}, base_url {BASE}")

# models
ms = c.models.list()
check("models.list returns kokoro-82m", [m.id for m in ms.data] == ["kokoro-82m"], str([m.id for m in ms.data]))

# plain requests
r = c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="Hello from the OpenAI SDK.")
sr, ch, sw, secs = wav_info(r.content)
check("create without response_format -> wav 24 kHz mono 16-bit", (sr, ch, sw) == (24000, 1, 2) and secs > 1.0, f"{sr} Hz {ch}ch {secs:.2f}s")
r = c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="Hello.", response_format="wav")
check("create response_format=wav", r.content[:4] == b"RIFF", f"{len(r.content)} bytes")
r = c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="Hello.", response_format="pcm")
check("create response_format=pcm (raw, no header)", r.content[:4] != b"RIFF" and len(r.content) > 10000, f"{len(r.content)} bytes")
slow = wav_info(c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="The quick brown fox jumps over the lazy dog.", speed=0.5, response_format="wav").content)[3]
fast = wav_info(c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="The quick brown fox jumps over the lazy dog.", speed=2.0, response_format="wav").content)[3]
check("speed 0.5 is slower than speed 2.0", slow > 2 * fast, f"{slow:.2f}s vs {fast:.2f}s")
a = c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="Same text.").content
b = c.audio.speech.create(model="kokoro-82m", voice="bf_emma", input="Same text.").content
check("different voices give different audio", a != b)
b2 = c.audio.speech.create(model="kokoro-82m", voice={"id": "bf_emma"}, input="Same text.").content
check("voice object {id} equals voice name", b == b2)
r = c.audio.speech.create(model="any-model-name", voice="af_heart", input="Hello.")
check("model name is not enforced", r.content[:4] == b"RIFF")
r = c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="Hello.", instructions="Speak cheerfully.")
check("instructions accepted and ignored", r.content[:4] == b"RIFF")
r = c.audio.speech.create(model="kokoro-82m", voice="ff_siwis", input="Bonjour, tout le monde.")
check("non-English voice", wav_info(r.content)[3] > 0.8)
long_text = ("This is a sentence that makes the input long. " * 120)  # about 5500 characters, above OpenAI's 4096 limit
r = c.audio.speech.create(model="kokoro-82m", voice="af_heart", input=long_text, response_format="pcm")
check("input over 4096 characters works (extension)", len(r.content) > 500000, f"{len(r.content)/48000:.0f}s of audio")

# errors map to SDK exception types, with OpenAI-shaped error bodies
e = raises(lambda: c.audio.speech.create(model="kokoro-82m", voice="nope", input="x"), BadRequestError)
check("unknown voice -> BadRequestError", isinstance(e, BadRequestError) and "unknown voice" in str(e), str(e)[:90])
check("error body has OpenAI shape {error:{message,type}}", isinstance(e, BadRequestError) and isinstance(e.body, dict)
      and {"message", "type"} <= set(e.body), str(getattr(e, "body", None))[:90])
e = raises(lambda: c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="x", response_format="mp3"), BadRequestError)
check("response_format=mp3 -> BadRequestError", isinstance(e, BadRequestError), str(e)[:90])
e = raises(lambda: c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="x", speed=4.0), BadRequestError)
check("speed=4.0 (valid in OpenAI, above our 2.0) -> BadRequestError", isinstance(e, BadRequestError), str(e)[:90])
e = raises(lambda: c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="  "), BadRequestError)
check("blank input -> BadRequestError", isinstance(e, BadRequestError), str(e)[:90])
e = raises(lambda: c.post("/nothing", cast_to=object), NotFoundError)
check("unknown path -> NotFoundError", isinstance(e, NotFoundError), str(e)[:90])

# streaming: stream_format="audio"
n_chunks, total = 0, b""
with c.audio.speech.with_streaming_response.create(model="kokoro-82m", voice="af_heart", input="First sentence here. Second one follows. A third.",
                                                   response_format="pcm", stream_format="audio") as resp:
    for chunk in resp.iter_bytes():
        n_chunks += 1
        total += chunk
check("stream_format=audio: several chunks, all audio", n_chunks >= 3 and len(total) > 100000, f"{n_chunks} chunks, {len(total)/48000:.2f}s")
with c.audio.speech.with_streaming_response.create(model="kokoro-82m", voice="af_heart", input="One. Two. Three.", response_format="wav", stream_format="audio") as resp:
    wavb = b"".join(resp.iter_bytes())
check("stream_format=audio wav starts with RIFF header", wavb[:4] == b"RIFF" and wavb[8:12] == b"WAVE")


# streaming: stream_format="sse"
def sse_events(**kw):
    evs = []
    with c.audio.speech.with_streaming_response.create(model="kokoro-82m", voice="af_heart", stream_format="sse", **kw) as resp:
        ctype = resp.headers.get("content-type")
        for line in resp.iter_lines():
            if line.startswith("data: "):
                evs.append(json.loads(line[6:]))
    return ctype, evs


ctype, evs = sse_events(input="First sentence here. Second one follows. A third.", response_format="pcm")
types = [e["type"] for e in evs]
check("sse: content-type", ctype == "text/event-stream", ctype)
check("sse: speech.audio.delta events then one speech.audio.done", len(evs) >= 4 and types[-1] == "speech.audio.done"
      and set(types[:-1]) == {"speech.audio.delta"}, str(types))
audio = b"".join(base64.b64decode(e["audio"]) for e in evs if e["type"] == "speech.audio.delta")
check("sse: decoded audio length", len(audio) > 100000, f"{len(audio)/48000:.2f}s")
u = evs[-1].get("usage", {})
check("sse: done event usage has the three integer fields", set(u) == {"input_tokens", "output_tokens", "total_tokens"}
      and all(isinstance(v, int) for v in u.values()), str(u))
_, evs = sse_events(input="Hello there. Again.", response_format="wav")
audio = b"".join(base64.b64decode(e["audio"]) for e in evs if e["type"] == "speech.audio.delta")
check("sse with wav: decoded stream is a wav", audio[:4] == b"RIFF" and audio[8:12] == b"WAVE")
e = raises(lambda: c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="x", stream_format="bogus"), BadRequestError)
check("bad stream_format -> BadRequestError", isinstance(e, BadRequestError), str(e)[:90])


# async client
async def run_async():
    ac = AsyncOpenAI(base_url=BASE, api_key="unused", max_retries=0)
    r = await ac.audio.speech.create(model="kokoro-82m", voice="af_heart", input="Async hello.", response_format="wav")
    n = 0
    async with ac.audio.speech.with_streaming_response.create(model="kokoro-82m", voice="af_heart", input="One. Two. Three.",
                                                              response_format="pcm", stream_format="audio") as resp:
        async for ch in resp.iter_bytes():
            n += len(ch)
    both = await asyncio.gather(*[ac.audio.speech.create(model="kokoro-82m", voice="af_heart", input="Parallel request.", response_format="pcm")
                                  for _ in range(3)])
    return r.content, n, [len(x.content) for x in both]


content, n, lens = asyncio.run(run_async())
check("async client: create + stream", content[:4] == b"RIFF" and n > 10000, f"{len(content)} bytes, streamed {n} bytes")
check("async client: 3 parallel requests all succeed with the same audio", len(set(lens)) == 1 and lens[0] > 10000, str(lens))

# Kokoro extensions through the SDK (extra_body / raw requests)
vs = c.get("/voices", cast_to=object)
check("GET /voices (extension) via SDK", isinstance(vs, dict) and len(vs["data"]) == 54, f"{len(vs['data'])} voices")
ls = c.get("/languages", cast_to=object)
check("GET /languages (extension) via SDK", isinstance(ls, dict) and len(ls["data"]) == 9, f"{len(ls['data'])} languages")
r = c.audio.speech.create(model="kokoro-82m", voice="af_heart", input="Hello.", response_format="pcm", extra_body={"lang": "en-gb"})
check("extra_body lang (extension)", len(r.content) > 10000)

print(f"\n{len(fails)} failure(s)" if fails else "\nall passed")
sys.exit(1 if fails else 0)
