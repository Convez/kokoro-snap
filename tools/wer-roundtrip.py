"""Whisper round-trip: transcribe synthesized audio, report normalized WER vs the input text."""
import re, sys
import numpy as np, soundfile as sf
from faster_whisper import WhisperModel

REF = "The quick brown fox jumps over the lazy dog."
def norm(s): return re.sub(r"[^a-z0-9 ]", "", s.lower().replace("-", " ")).split()
def wer(r, h):
    d = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        p, d[0] = d[0], i
        for j, hw in enumerate(h, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (rw != hw))
    return d[len(h)] / len(r)

m = WhisperModel("small", device="cpu", compute_type="int8")
for f in sys.argv[1:]:
    a, sr = sf.read(f, dtype="float32")
    assert sr == 24000 and a.ndim == 1, (sr, a.shape)
    a = np.interp(np.arange(0, len(a), 1.5), np.arange(len(a)), a).astype("float32")  # 24k -> 16k
    segs, _ = m.transcribe(a, language="en", beam_size=5)
    hyp = " ".join(s.text.strip() for s in segs)
    print(f"{f}: '{hyp}' WER={wer(norm(REF), norm(hyp)):.3f}")
