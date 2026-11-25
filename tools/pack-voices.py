"""Pack Kokoro voice .bin files (float32, shape (N,1,256)) into the voices.npz that kokoro-onnx loads."""
import glob, os, sys
import numpy as np

src, dst = sys.argv[1], sys.argv[2]
voices = {}
for p in sorted(glob.glob(os.path.join(src, "*.bin"))):
    name = os.path.basename(p)[:-4]
    if name == "af":  # no .pt twin in the pinned hexgrad revision; not shipped
        continue
    voices[name] = np.fromfile(p, dtype=np.float32).reshape(-1, 1, 256)
np.savez(dst, **voices)
print(f"packed {len(voices)} voices -> {dst}")
