"""Transcribe <dir>/<id>.wav with Whisper and report normalized WER (CER for ja/zh) per phrase in phrases.json."""
import json, re, sys, unicodedata
import numpy as np, soundfile as sf
from faster_whisper import WhisperModel

d = sys.argv[1]
phrases = json.load(open(sys.argv[2] if len(sys.argv) > 2 else "tools/phrases.json"))
only = set(sys.argv[3].split(",")) if len(sys.argv) > 3 else None

def norm(s):
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"[^\w\s]", "", s).split()

def dist(r, h):
    dp = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        p, dp[0] = dp[0], i
        for j, hw in enumerate(h, 1):
            p, dp[j] = dp[j], min(dp[j] + 1, dp[j - 1] + 1, p + (rw != hw))
    return dp[len(h)] / max(len(r), 1)

m = WhisperModel("small", device="cpu", compute_type="int8")
for p in phrases:
    if only and p["id"] not in only:
        continue
    try:
        a, sr = sf.read(f"{d}/{p['id']}.wav", dtype="float32")
    except Exception as e:
        print(f"{p['id']:14s} NO AUDIO ({e})"); continue
    a = np.interp(np.arange(0, len(a), sr / 16000), np.arange(len(a)), a).astype("float32")
    segs, _ = m.transcribe(a, language=p["whisper"], beam_size=5)
    hyp = " ".join(s.text.strip() for s in segs)
    cjk = p["whisper"] in ("ja", "zh")
    r, h = ("".join(norm(p["text"])), "".join(norm(hyp))) if cjk else (norm(p["text"]), norm(hyp))
    r, h = (list(r), list(h)) if cjk else (r, h)
    print(f"{p['id']:14s} {'CER' if cjk else 'WER'}={dist(r, h):.3f} dur={len(a)/16000:.1f}s | {hyp}")
