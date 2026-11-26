#!/bin/bash
# `kokoro speak ...` is handled here; every other verb goes to modelctl.
if [ "${1:-}" = "speak" ]; then
  shift
  host="$(modelctl get http.host)"
  port="$(modelctl get http.port)"
  [ "$host" = "0.0.0.0" ] && host="127.0.0.1"
  exec python3 "$SNAP/bin/kokoro-speak.py" --url "http://${host}:${port}/v1" "$@"
fi
if [ "${1:-}" = "languages" ]; then
  shift
  host="$(modelctl get http.host)"
  port="$(modelctl get http.port)"
  [ "$host" = "0.0.0.0" ] && host="127.0.0.1"
  exec python3 "$SNAP/bin/kokoro-languages.py" --url "http://${host}:${port}/v1" "$@"
fi
if [ "${1:-}" = "voices" ]; then
  shift
  host="$(modelctl get http.host)"
  port="$(modelctl get http.port)"
  [ "$host" = "0.0.0.0" ] && host="127.0.0.1"
  exec python3 "$SNAP/bin/kokoro-voices.py" --url "http://${host}:${port}/v1" "$@"
fi
exec "$SNAP/bin/modelctl" "$@"
