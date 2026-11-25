#!/bin/bash
# `kokoro speak ...` is handled here; every other verb goes to modelctl.
if [ "${1:-}" = "speak" ]; then
  shift
  host="$(modelctl get http.host)"
  port="$(modelctl get http.port)"
  exec python3 "$SNAP/bin/kokoro-speak.py" --url "http://${host}:${port}/v1" "$@"
fi
exec "$SNAP/bin/modelctl" "$@"
