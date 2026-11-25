# Licence audit

Repo `LICENSE` is currently the GPL-3.0 text copied from the nomic-embed sibling. The snap source licence is still to be decided before any move under `canonical/`.
Redistribution of GPL-3.0 components is allowed. Obligations: ship the licence text, keep the source available,
state it in the NOTICE and the snap description. espeak-ng is distributed through `espeakng-loader` as a binary
plus data inside the `kokoro-onnx` component, loaded in-process by `phonemizer`.

| Component | Licence | Source | Pin | Redistributable |
|---|---|---|---|---|
| Kokoro-82M weights (ONNX export) | Apache-2.0 | https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX | rev 1939ad2a8e416c0acfeecc08a694d14ef25f2231, `onnx/model.onnx` sha256 8fbea51e…34cb | yes |
| Kokoro-82M original weights (cross-check only, not shipped) | Apache-2.0 | https://huggingface.co/hexgrad/Kokoro-82M | rev f3ff3571791e39611d31c381e3a41a3af07b4987, `kokoro-v1_0.pth` sha256 496dba11…ad1e4 | yes |
| 54 voice packs | Apache-2.0 (repo level, no per-file licence) | same ONNX repo | sha256 of each file in `SHA256SUMS.model`; byte-identical to the hexgrad `.pt` voices; packed `voices.npz` sha256 bca610b8…bf7d equals thewh1teagle release `voices-v1.0.bin` | yes (presumed Apache-2.0) |
| kokoro-onnx 0.6.1 | MIT | https://github.com/thewh1teagle/kokoro-onnx | `requirements/kokoro-onnx.txt` | yes |
| onnxruntime 1.32.0 | MIT | PyPI | same | yes |
| numpy 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | PyPI | same | yes |
| phonemizer 3.6.0 | GPL-3.0-or-later | PyPI | same | yes, GPL obligations |
| espeakng-loader 0.2.4 (MIT, bundles espeak-ng) | MIT loader, GPL-3.0 bundled | https://github.com/thewh1teagle/espeakng-loader | same | yes, GPL obligations |
| espeak-ng | GPL-3.0-or-later | https://github.com/espeak-ng/espeak-ng | via espeakng-loader | yes, GPL obligations |
| flatbuffers, packaging | Apache-2.0 (packaging: Apache-2.0 OR BSD-2-Clause) | PyPI | same | yes |
| protobuf, joblib, cloudpickle | BSD-3-Clause | PyPI | same | yes |
| attrs | MIT | PyPI | same | yes |
| typing-extensions | PSF-2.0 | PyPI | same | yes |
| dlinfo 2.0.0 | not stated in PyPI metadata | PyPI | same | UNCLEAR, check before upstreaming |
| modelctl (inference-snaps-cli) v2.0.0-rc.2 | see upstream | https://github.com/canonical/inference-snaps | release tarball | yes (Canonical) |

Open items: dlinfo licence; per-file licence of voices; decide the snap source licence (LICENSE is a copy of the sibling GPL-3.0).
