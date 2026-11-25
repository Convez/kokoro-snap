"""Pack Kokoro voice .bin files (float32, shape (N,1,256)) into the voices.npz that kokoro-onnx loads.

Pure stdlib (no numpy) so `make init` works on a bare CI runner. Output is an
uncompressed .npz (zip of .npy v1.0 files) identical to numpy.savez.
"""
import glob, os, struct, sys, zipfile

src, dst = sys.argv[1], sys.argv[2]


def npy(raw):
    n = len(raw) // (256 * 4)
    assert n * 256 * 4 == len(raw), "unexpected voice file size"
    hdr = "{'descr': '<f4', 'fortran_order': False, 'shape': (%d, 1, 256), }" % n
    hdr += " " * ((64 - (10 + len(hdr) + 1) % 64) % 64) + "\n"
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(hdr)) + hdr.encode("latin1") + raw


count = 0
with zipfile.ZipFile(dst, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
    for p in sorted(glob.glob(os.path.join(src, "*.bin"))):
        name = os.path.basename(p)[:-4]
        if name == "af":  # no .pt twin in the pinned hexgrad revision; not shipped
            continue
        zi = zipfile.ZipInfo(name + ".npy", date_time=(1980, 1, 1, 0, 0, 0))
        zi.external_attr = 0o600 << 16
        with z.open(zi, "w", force_zip64=True) as f:
            f.write(npy(open(p, "rb").read()))
        count += 1
print(f"packed {count} voices -> {dst}")
