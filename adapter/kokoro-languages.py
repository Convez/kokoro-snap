#!/usr/bin/env python3
"""kokoro languages: list the languages offered by the local Kokoro service."""
import argparse, json, sys, urllib.error, urllib.request

p = argparse.ArgumentParser(
    prog="kokoro languages",
    description="List the languages offered by the local Kokoro service, with a quality status and voice count. "
                "Unsupported languages (Japanese, Chinese) are hidden unless --all is given.",
    epilog="""examples:
  kokoro languages
  kokoro languages --all
  kokoro languages --json""",
    formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--json", action="store_true", help="print the raw API response")
p.add_argument("--all", action="store_true", help="include unsupported languages (Japanese, Chinese)")
p.add_argument("--url", required=True, help=argparse.SUPPRESS)
a = p.parse_args()
try:
    with urllib.request.urlopen(a.url.rstrip("/") + "/languages", timeout=30) as r:
        langs = json.load(r)["data"]
except (urllib.error.URLError, OSError) as e:
    sys.exit(f"error: {e} (is the service running? try 'kokoro status')")
if not a.all:
    langs = [x for x in langs if x["supported"]]
if a.json:
    print(json.dumps({"object": "list", "data": langs}, indent=2))
    sys.exit(0)
print(f"{'LANGUAGE':<22}{'CODE':<8}{'STATUS':<13}{'VOICES':<8}PREFIX")
for x in langs:
    print(f"{x['name']:<22}{x['id']:<8}{x['status']:<13}{x['voice_count']:<8}{x['voice_prefix']}")
print("\nUse a voice name from `kokoro voices --language <name>`; the voice prefix selects the language.")
