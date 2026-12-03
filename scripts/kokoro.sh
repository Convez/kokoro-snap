#!/bin/bash
# Speech verbs (speak, voices, languages) are handled here; every other verb goes to modelctl.
# modelctl does not know the speech verbs, so help for them is added here too.

speech_url() {
  local host port
  host="$(modelctl get http.host)"
  port="$(modelctl get http.port)"
  [ "$host" = "0.0.0.0" ] && host="127.0.0.1"
  echo "http://${host}:${port}/v1"
}

# modelctl's own help, with the speech verbs listed before "Additional Commands:".
main_help() {
  "$SNAP/bin/modelctl" "$@" | awk '
    /^Additional Commands:/ && !done {
      print "Speech Commands:"
      print "  speak        Synthesize text to an audio file"
      print "  voices       List available voices"
      print "  languages    List available languages"
      print ""
      print "Shell Completion:"
      print "  completion   Generate the completion script for bash, zsh or fish"
      print ""
      done = 1
    }
    { print }'
}

case "${1:-}" in
  __complete)
    # What the shell completion scripts call (hidden verb): modelctl's answers plus the speech verbs.
    shift
    exec python3 "$SNAP/bin/kokoro-complete.py" "$@"
    ;;
  speak|voices|languages)
    cmd="$1"
    shift
    exec python3 "$SNAP/bin/kokoro-${cmd}.py" --url "$(speech_url)" "$@"
    ;;
  help)
    case "${2:-}" in
      speak|voices|languages) exec python3 "$SNAP/bin/kokoro-${2}.py" --url unused --help ;;
      "") main_help help; exit 0 ;;
    esac
    ;;
  ""|-h|--help)
    main_help "$@"
    exit 0
    ;;
esac
exec "$SNAP/bin/modelctl" "$@"
