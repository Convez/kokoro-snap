#!/bin/bash
set -euo pipefail
modelctl diagnose --serve-fallback=openai

engine="$(modelctl status --format=json | jq -er .engine)"
exec modelctl run --share-provider -- "$SNAP/engines/$engine/server" "$@"
