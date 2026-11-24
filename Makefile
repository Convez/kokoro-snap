SHELL := /bin/bash

.PHONY: all help init build install upload smoke-test install-deps init-submodules download-models

# `hf` comes from the Nix dev shell (flake.nix + nix-direnv). Run `direnv allow`
# or `nix develop` first. No pipx / host install needed.
hf := hf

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
	@command -v $(hf) >/dev/null 2>&1 || { \
		echo "hf not found: enter the Nix dev shell (direnv allow / nix develop)"; \
		exit 1; \
	}

init-submodules:
	@echo "Initializing submodules..."
	@if git submodule status | grep -q '^-'; then \
		git submodule update --init; \
	fi

# TODO: Update to match the expected model(s):
download-models: download-model-E4B-Q4_K_M

# TODO: Update to match the model. Add one target per model.
download-model-E4B-Q4_K_M:
	$(hf) download unsloth/gemma-4-E4B-it-GGUF gemma-4-E4B-it-Q4_K_M.gguf \
		--local-dir model-weights/model-e4b-q4-k-m-gguf/
