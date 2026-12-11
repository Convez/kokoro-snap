SHELL := /bin/bash

.PHONY: all help init build install upload smoke-test install-deps init-submodules download-models

# Use `hf` from the Nix dev shell (flake.nix + nix-direnv) when it is on PATH. Otherwise (CI runners,
# canonical/inference-snaps-dev build-publish-snap.yaml) run it through pipx, like the other inference snaps.
hf := $(shell command -v hf >/dev/null 2>&1 && echo hf || echo 'pipx run --spec "huggingface_hub[cli]" hf')

# TODO: Replace with snap name
SNAP_NAME ?= kokoro

ENGINE ?= cpu

all: help

#
# Main targets
#

help: ## Show this help message
	@echo "Usage: make <target>"
	@echo
	@echo "Targets:"
	@# List all targets with descriptions (lines starting with '##'):
	@grep -E '^[a-zA-Z0-9_-]+:.*## .*$$' $(MAKEFILE_LIST) | \
		sort | \
		awk 'BEGIN {FS = ":.*## "}; {printf "  %-11s %s\n", $$1, $$2}'

init: init-submodules install-deps download-models ## Initialize the build environment (dependencies, model weights, submodules, etc.)

build: ## Build the snap
	./dev/build.sh

install: ## Install the snap
	./dev/install.sh

upload: ## Upload the snap
	./dev/upload.sh

smoke-test: ## Run smoke tests (override with SNAP_NAME=... ENGINE=...)
	sudo ./dev/smoke-test.sh $(SNAP_NAME) $(ENGINE)

#
# Supporting targets
#

install-deps:
	@# Need either `hf` (Nix dev shell) or pipx (to run the hf CLI).
	@command -v hf >/dev/null 2>&1 || command -v pipx >/dev/null 2>&1 || { \
		sudo apt-get update; \
		sudo apt-get install -y pipx; \
	}

init-submodules:
	@echo "Initializing submodules..."
	@if git submodule status | grep -q '^-'; then \
		git submodule update --init; \
	fi

# Kokoro-82M ONNX export (Apache-2.0), pinned to a commit. Never use `main`.
# Hashes of every file are in SHA256SUMS.model; the weights were cross-checked
# against hexgrad/Kokoro-82M @ f3ff3571791e39611d31c381e3a41a3af07b4987.
KOKORO_ONNX_REPO := onnx-community/Kokoro-82M-v1.0-ONNX
KOKORO_ONNX_REV  := 1939ad2a8e416c0acfeecc08a694d14ef25f2231
KOKORO_DL        := downloads/onnx-hf
KOKORO_COMP      := components/model-kokoro-82m

download-models: download-model-kokoro-82m

download-model-kokoro-82m:
	$(hf) download $(KOKORO_ONNX_REPO) onnx/model.onnx --revision $(KOKORO_ONNX_REV) --local-dir $(KOKORO_DL)
	$(hf) download $(KOKORO_ONNX_REPO) --include "voices/*" --revision $(KOKORO_ONNX_REV) --local-dir $(KOKORO_DL)
	cd $(KOKORO_DL) && sha256sum --check --quiet ../../SHA256SUMS.model
	mkdir -p $(KOKORO_COMP)
	cp $(KOKORO_DL)/onnx/model.onnx $(KOKORO_COMP)/model.onnx
	python3 tools/pack-voices.py $(KOKORO_DL)/voices $(KOKORO_COMP)/voices.npz
