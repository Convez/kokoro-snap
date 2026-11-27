#!/usr/bin/env python3
"""kokoro speak: synthesize text through the local Kokoro API."""
import argparse, json, os, sys, urllib.error, urllib.request

p = argparse.ArgumentParser(
    prog="kokoro speak",
    description="Synthesize speech with the local Kokoro service. Use -o to write a 24 kHz mono 16-bit WAV file, or "
                "--stream to send the audio to standard output as it is generated (for piping into a player).",
    epilog="""examples:
  kokoro speak "Hello from Kokoro." -o out.wav
  kokoro speak "Good evening." --voice bf_emma --speed 1.1 -o out.wav
  kokoro speak "Good evening." -v bf_emma -s 1.1 -o out.wav
  echo "Text from stdin." | kokoro speak -o out.wav
  kokoro speak "First sentence. Second sentence. Third." --stream | ffplay -nodisp -autoexit -loglevel error -i -

The voice prefix selects the language (see 'kokoro languages' and 'kokoro voices').
The default voice is set with: kokoro set default-voice=<voice> --assume-yes""",
    formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("text", nargs="?", help="text to speak (default: read stdin)")
g = p.add_mutually_exclusive_group(required=True)
g.add_argument("-o", "--output", help="write a WAV file")
g.add_argument("--stream", action="store_true",
               help="write WAV audio to stdout as it is generated, one chunk per sentence (pipe it into a player)")
p.add_argument("-v", "--voice", default=None, help="voice name, e.g. af_heart (default: the configured default-voice)")
p.add_argument("-s", "--speed", type=float, default=1.0, help="0.5 to 2.0 (default 1.0)")
p.add_argument("--url", required=True, help=argparse.SUPPRESS)
a = p.parse_args()
text = a.text if a.text is not None else sys.stdin.read()
body = {"input": text, "speed": a.speed, "response_format": "wav"}
if a.voice:
    body["voice"] = a.voice
if a.stream:
    body["stream_format"] = "audio"
    if sys.stdout.isatty():
        sys.exit("error: --stream writes binary audio to stdout; pipe it into a player, e.g. "
                 "'| ffplay -nodisp -autoexit -loglevel error -i -', or redirect it to a file")
req = urllib.request.Request(a.url.rstrip("/") + "/audio/speech", json.dumps(body).encode(),
                             {"Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req, timeout=300) as r:
        out = sys.stdout.buffer if a.stream else open(a.output, "wb")
        n = 0
        try:
            while chunk := r.read1(65536):  # read1: hand over each chunk as it arrives, do not wait to fill the buffer
                out.write(chunk)
                out.flush()
                n += len(chunk)
        finally:
            if not a.stream:
                out.close()
except BrokenPipeError:
    # the player closed the pipe (e.g. quit early); silence the flush-at-exit error too
    os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    sys.exit(0)
except urllib.error.HTTPError as e:
    sys.exit(f"error: {e.code} {e.read().decode(errors='replace')}")
except (urllib.error.URLError, OSError) as e:
    sys.exit(f"error: {e} (is the service running? try 'kokoro status')")
if not a.stream:
    print(f"wrote {a.output} ({n} bytes)")
