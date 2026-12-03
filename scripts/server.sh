#!/bin/bash
set -euo pipefail
modelctl diagnose --serve-fallback=openai

# `modelctl status` does not read the host hardware (`modelctl engine` and `modelctl model` do, and need hardware-observe).
engine="$(modelctl status --format=json | jq -er .engine)"
exec modelctl run --share-provider -- "$SNAP/engines/$engine/server" "$@"
