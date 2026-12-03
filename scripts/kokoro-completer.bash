# Bash completion for the kokoro snap. snapd sources this inside the snap (apps.kokoro.completer).
#
# Inside the snap `kokoro` is not on PATH, so define it as a function that runs the snap's entry script. modelctl's
# generated completion script (cobra) then calls `kokoro __complete ...`, which kokoro.sh answers: modelctl's verbs
# plus the speech verbs (speak, voices, languages) and their flags and voice names.

# Force bash's basic internal implementation instead of bash-completion's _init_completion
# (see https://github.com/canonical/inference-snaps/issues/183).
unset -f _init_completion

kokoro() { "$SNAP/bin/kokoro.sh" "$@"; }

source <(kokoro completion bash)
