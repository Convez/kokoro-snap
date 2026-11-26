#!/usr/bin/env python3
"""kokoro voices: list the voices offered by the local Kokoro service."""
import argparse, json, sys, urllib.error, urllib.request

p = argparse.ArgumentParser(
    prog="kokoro voices",
    description="List the voices offered by the local Kokoro service. The first letter of a voice name is its language, "
                "the second its gender (f/m). Unsupported voices (Japanese, Chinese) are hidden unless --all is given.",
    epilog="""examples:
  kokoro voices
  kokoro voices --language french      (or: kokoro voices -l french)
  kokoro voices -a --json""",
    formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--json", action="store_true", help="print the raw API response")
p.add_argument("-l", "--language", help="filter by language substring, e.g. english, french")
p.add_argument("-a", "--all", action="store_true", help="include unsupported voices (Japanese, Chinese)")
p.add_argument("--url", required=True, help=argparse.SUPPRESS)
a = p.parse_args()
try:
    with urllib.request.urlopen(a.url.rstrip("/") + "/voices", timeout=30) as r:
        resp = json.load(r)
except (urllib.error.URLError, OSError) as e:
    sys.exit(f"error: {e} (is the service running? try 'kokoro status')")
voices = resp["data"]
if a.language:
    voices = [v for v in voices if a.language.lower() in v["language"].lower()]
if not a.all:
    voices = [v for v in voices if v["supported"]]
if a.json:
    print(json.dumps({"object": "list", "data": voices}, indent=2))
    sys.exit(0)
print(f"{'VOICE':<14}{'LANGUAGE':<20}{'GENDER':<9}NOTES")
for v in voices:
    note = ", ".join(n for n in ("default" if v["default"] else "", "" if v["supported"] else "unsupported") if n)
    print(f"{v['id']:<14}{v['language']:<20}{v['gender']:<9}{note}")
