#!/usr/bin/env python3
"""Tests of adapter/kokoro-complete.py (the backend of `kokoro __complete`). Standard library only.
Usage: python3 tools/test-completion.py"""
import http.server, json, os, subprocess, sys, tempfile, threading, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "adapter", "kokoro-complete.py")
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        fails.append(name)


# a fake modelctl: answers `__complete` like cobra and `get`
tmp = tempfile.mkdtemp()
fake = os.path.join(tmp, "modelctl")
open(fake, "w").write(textwrap.dedent("""\
    #!/bin/sh
    if [ "$1" = "__complete" ]; then
      shift
      case "$*" in
        "") printf 'status\\tShow the status\\nget\\tPrint configurations\\nhelp\\tHelp about any command\\n:4\\n' ;;
        "get "*) printf 'http.host\\nhttp.port\\n:0\\n' ;;
        *) printf ':4\\n' ;;
      esac
    elif [ "$1" = "get" ]; then
      case "$2" in http.host) echo 127.0.0.1;; http.port) echo "$FAKE_PORT";; esac
    fi
    """))
os.chmod(fake, 0o755)


class API(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/v1/voices":
            body = {"data": [{"id": "af_heart", "language": "English (US)", "gender": "female", "supported": True},
                             {"id": "bf_emma", "language": "English (GB)", "gender": "female", "supported": True},
                             {"id": "jf_alpha", "language": "Japanese", "gender": "female", "supported": False}]}
        elif self.path == "/v1/languages":
            body = {"data": [{"name": "English (US)"}, {"name": "English (GB)"}, {"name": "French"}]}
        else:
            self.send_response(404); self.end_headers(); return
        b = json.dumps(body).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


srv = http.server.HTTPServer(("127.0.0.1", 0), API)
threading.Thread(target=srv.serve_forever, daemon=True).start()
PORT = srv.server_address[1]


def complete(*args, port=None):
    env = {**os.environ, "KOKORO_MODELCTL": fake, "FAKE_PORT": str(port or PORT)}
    env.pop("KOKORO_URL", None)
    r = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env, timeout=30)
    lines = r.stdout.splitlines()
    directive = int(lines.pop()[1:]) if lines and lines[-1].startswith(":") else None
    return [l.split("\t")[0] for l in lines], directive


v, d = complete("")
check("first word: modelctl verbs plus speech verbs", {"status", "get", "speak", "voices", "languages"} <= set(v), str(v))
check("speech verbs come before help", v.index("speak") < v.index("help"))
v, _ = complete("sp"); check("first word prefix 'sp' -> speak", v == ["speak"], str(v))
v, _ = complete("vo"); check("prefix 'vo' -> voices", v == ["voices"], str(v))
v, _ = complete("help", ""); check("help <TAB> includes speech verbs", "speak" in v and "voices" in v, str(v))
v, d = complete("get", ""); check("modelctl verbs pass through (get keys)", v == ["http.host", "http.port"] and d == 0, f"{v} directive {d}")
v, d = complete("speak", "-"); check("speak flags", {"--output", "--stream", "--voice", "--speed", "-o", "-v", "-s"} <= set(v), str(v))
check("speak flags: no file completion", d == 4, f"directive {d}")
v, _ = complete("speak", "--st"); check("speak --st -> --stream", v == ["--stream"], str(v))
v, _ = complete("speak", "-o", "out.wav", "--"); check("speak: --stream not offered after --output", "--stream" not in v and "--output" not in v, str(v))
v, _ = complete("speak", "--stream", "-"); check("speak: --output not offered after --stream", "--output" not in v and "-o" not in v, str(v))
v, d = complete("speak", "-o", ""); check("speak -o <TAB> -> file names (default directive)", v == [] and d == 0, f"directive {d}")
v, d = complete("speak", "--voice", ""); check("speak --voice -> supported voices from the API", v == ["af_heart", "bf_emma"], str(v))
v, _ = complete("speak", "-v", "bf"); check("speak -v bf -> bf_emma", v == ["bf_emma"], str(v))
v, _ = complete("speak", "-s", ""); check("speak -s -> speeds", "0.5" in v and "2.0" in v, str(v))
v, d = complete("speak", ""); check("speak positional text: nothing, no file completion", v == [] and d == 4, f"{v} {d}")
v, _ = complete("voices", "--"); check("voices flags", {"--json", "--language", "--all"} <= set(v), str(v))
v, _ = complete("voices", "-l", ""); check("voices -l -> languages from the API", v == ["english", "french"], str(v))
v, _ = complete("languages", "--"); check("languages flags", {"--json", "--all"} <= set(v) and "--language" not in v, str(v))
v, d = complete("speak", "--voice", "", port=9); check("API down: voice completion is empty, no error", v == [] and d == 4, f"{v} {d}")
r = subprocess.run([sys.executable, SCRIPT, "speak", "-v", ""], capture_output=True, text=True, env={**os.environ, "KOKORO_MODELCTL": "/nonexistent", "FAKE_PORT": "1"}, timeout=30)
check("modelctl missing: still exits 0 with a directive", r.returncode == 0 and r.stdout.strip().endswith(":4"), r.stdout.strip()[-20:])
print(f"\n{len(fails)} failure(s)" if fails else "\nall passed"); sys.exit(1 if fails else 0)
