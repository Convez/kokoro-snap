#!/usr/bin/env python3
"""kokoro speak: synthesize text through the local Kokoro API."""
import argparse, json, sys, urllib.error, urllib.request

p = argparse.ArgumentParser(
    prog="kokoro speak",
    description="Synthesize speech with the local Kokoro service and write a 24 kHz mono 16-bit WAV file.",
    epilog="""examples:
  kokoro speak "Hello from Kokoro." -o out.wav
  kokoro speak "Good evening." --voice bf_emma --speed 1.1 -o out.wav
  kokoro speak "Good evening." -v bf_emma -s 1.1 -o out.wav
  echo "Text from stdin." | kokoro speak -o out.wav

The voice prefix selects the language (see 'kokoro languages' and 'kokoro voices').
The default voice is set with: kokoro set default-voice=<voice> --assume-yes""",
    formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("text", nargs="?", help="text to speak (default: read stdin)")
p.add_argument("-o", "--output", required=True, help="output file (.wav)")
p.add_argument("-v", "--voice", default=None, help="voice name, e.g. af_heart (default: the configured default-voice)")
p.add_argument("-s", "--speed", type=float, default=1.0, help="0.5 to 2.0 (default 1.0)")
p.add_argument("--url", required=True, help=argparse.SUPPRESS)
a = p.parse_args()
text = a.text if a.text is not None else sys.stdin.read()
body = {"input": text, "speed": a.speed, "response_format": "wav"}
if a.voice:
    body["voice"] = a.voice
req = urllib.request.Request(a.url.rstrip("/") + "/audio/speech", json.dumps(body).encode(),
                             {"Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req, timeout=300) as r, open(a.output, "wb") as f:
        n = 0
        while chunk := r.read(65536):
            f.write(chunk); n += len(chunk)
except urllib.error.HTTPError as e:
    sys.exit(f"error: {e.code} {e.read().decode(errors='replace')}")
except (urllib.error.URLError, OSError) as e:
    sys.exit(f"error: {e} (is the service running? try 'kokoro status')")
print(f"wrote {a.output} ({n} bytes)")
