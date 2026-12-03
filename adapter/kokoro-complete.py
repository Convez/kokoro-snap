#!/usr/bin/env python3
"""Backend of `kokoro __complete`, the hidden command that the shell completion scripts call.

modelctl (cobra) answers for its own verbs. This script adds the speech verbs (speak, voices, languages), which modelctl
does not know, completes their flags and values, and passes everything else through to modelctl.
Output format (cobra): one completion per line, optionally "value<TAB>description", then a line ":<directive>"
(bit flags: 1 error, 2 no space, 4 no file completion, 0 default = let the shell complete file names).
"""
import json
import os
import subprocess
import sys
import urllib.request

ERROR, NO_SPACE, NO_FILE, DEFAULT = 1, 2, 4, 0

MODELCTL = os.environ.get("KOKORO_MODELCTL") or os.path.join(os.environ.get("SNAP", ""), "bin", "modelctl")

VERBS = {
    "speak": "Synthesize text to an audio file",
    "voices": "List available voices",
    "languages": "List available languages",
}
# (short, long, description, value kind). Kinds: None = no value, file, voice, speed, language
FLAGS = {
    "speak": [
        ("-o", "--output", "write a WAV file", "file"),
        ("", "--stream", "stream a WAV to stdout", None),
        ("-v", "--voice", "voice name", "voice"),
        ("-s", "--speed", "speaking speed, 0.5 to 2.0", "speed"),
        ("-h", "--help", "show help", None),
    ],
    "voices": [
        ("", "--json", "print the raw API response", None),
        ("-l", "--language", "filter by language", "language"),
        ("-a", "--all", "include unsupported voices", None),
        ("-h", "--help", "show help", None),
    ],
    "languages": [
        ("", "--json", "print the raw API response", None),
        ("", "--all", "include unsupported languages", None),
        ("-h", "--help", "show help", None),
    ],
}
EXCLUSIVE = {"speak": [{"-o", "--output"}, {"--stream"}]}  # at most one flag from each group of a pair
SPEEDS = [("0.5", "half speed"), ("0.75", ""), ("1.0", "normal"), ("1.25", ""), ("1.5", ""), ("2.0", "double speed")]
FALLBACK_LANGUAGES = ["english", "spanish", "french", "hindi", "italian", "portuguese", "japanese", "chinese"]


def emit(lines, directive):
    for line in lines:
        print(line)
    print(f":{directive}")
    sys.stderr.write(f"Completion ended with directive: {directive}\n")


def modelctl_complete(args):
    try:
        r = subprocess.run([MODELCTL, "__complete", *args], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return [], NO_FILE
    lines = r.stdout.splitlines()
    directive = NO_FILE
    if lines and lines[-1].startswith(":"):
        try:
            directive = int(lines.pop()[1:])
        except ValueError:
            pass
    return lines, directive


def api_base():
    if os.environ.get("KOKORO_URL"):
        return os.environ["KOKORO_URL"].rstrip("/")

    def get(key):
        r = subprocess.run([MODELCTL, "get", key], capture_output=True, text=True, timeout=10)
        return r.stdout.strip()
    host, port = get("http.host"), get("http.port")
    if not port:
        raise OSError("no port")
    return f"http://{'127.0.0.1' if host in ('', '0.0.0.0') else host}:{port}/v1"


def api_json(path):
    try:
        with urllib.request.urlopen(api_base() + path, timeout=2) as r:
            return json.load(r)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def starting_with(items, prefix):
    return [i for i in items if i.split("\t")[0].startswith(prefix)]


def flag_values(kind, cur):
    if kind == "file":
        return [], DEFAULT
    if kind == "speed":
        return starting_with([f"{v}\t{d}" if d else v for v, d in SPEEDS], cur), NO_FILE
    if kind == "voice":
        data = api_json("/voices")
        if not data:
            return [], NO_FILE
        out = [f"{v['id']}\t{v.get('language', '')}, {v.get('gender', '')}" for v in data.get("data", []) if v.get("supported", True)]
        return starting_with(out, cur), NO_FILE
    if kind == "language":
        data = api_json("/languages")
        names = sorted({d["name"].split()[0].lower() for d in data.get("data", []) if d.get("name")}) if data else FALLBACK_LANGUAGES
        return starting_with(names, cur), NO_FILE
    return [], NO_FILE


def speech_complete(verb, args):
    cur, prior = args[-1], args[1:-1]
    flags = FLAGS[verb]
    value_flags = {n: kind for s, lng, _d, kind in flags for n in (s, lng) if n and kind}
    if prior and prior[-1] in value_flags:
        return flag_values(value_flags[prior[-1]], cur)
    if not cur.startswith("-"):
        return [], NO_FILE  # positional text (speak) or nothing to complete
    used = set(prior)
    blocked = set()
    for group in EXCLUSIVE.get(verb, []):
        if group & used:
            blocked |= set().union(*[g for g in EXCLUSIVE[verb] if g is not group])
    out = []
    for short, lng, desc, _kind in flags:
        if {short, lng} & used or {short, lng} & blocked:
            continue
        for name in (lng, short):
            if name and name.startswith(cur) and (cur != "-" or name == lng or name == short):
                out.append(f"{name}\t{desc}")
    return out, NO_FILE


def main():
    args = sys.argv[1:] or [""]
    if len(args) == 1 and not args[0].startswith("-"):  # first word: modelctl's verbs plus ours
        lines, directive = modelctl_complete(args)
        mine = [f"{v}\t{d}" for v, d in VERBS.items() if v.startswith(args[0])]
        at = next((i for i, line in enumerate(lines) if line.split("\t")[0] == "help"), len(lines))
        return emit(lines[:at] + mine + lines[at:], directive)
    if len(args) == 2 and args[0] == "help":
        lines, directive = modelctl_complete(args)
        mine = [f"{v}\t{d}" for v, d in VERBS.items() if v.startswith(args[1])]
        return emit(lines + mine, directive)
    if args[0] in VERBS:
        return emit(*speech_complete(args[0], args))
    return emit(*modelctl_complete(args))


if __name__ == "__main__":
    main()
