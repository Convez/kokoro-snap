{
  description = "kokoro inference snap: dev environment";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (s: f nixpkgs.legacyPackages.${s});
    in {
      # exposed so .envrc can load nix-direnv from the pinned nixpkgs
      # (no host install needed)
      packages = forAll (pkgs: { nix-direnv = pkgs.nix-direnv; });

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages = with pkgs; [
            git gh gnumake jq curl
            ffmpeg            # ffprobe for audio validation
            go                # whisper-asr-snap style adapter
            python3 uv        # tooling, WER script
            python3Packages.huggingface-hub  # `hf` CLI for weight fetch
            shellcheck yamllint
          ];
          shellHook = ''
            echo "kokoro dev shell: snapcraft/lxc come from the host (snaps)"
          '';
        };
      });
    };
}
