{
  description = "triewubi";

  inputs = {
    flake-utils.url = "github:numtide/flake-utils";
    nixpkgs.url = "git+https://github.com/NixOS/nixpkgs?ref=nixos-25.11";

    pyproject-nix = {
      url = "github:pyproject-nix/pyproject.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    uv2nix = {
      url = "github:pyproject-nix/uv2nix";
      inputs.pyproject-nix.follows = "pyproject-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    pyproject-build-systems = {
      url = "github:pyproject-nix/build-system-pkgs";
      inputs = {
        pyproject-nix.follows = "pyproject-nix";
        uv2nix.follows = "uv2nix";
        nixpkgs.follows = "nixpkgs";
      };
    };

    # Upstream data sources (flake = false → raw git checkouts, locked by flake.lock)
    rime-wubi-src = { url = "github:myshiqiqi/rime-wubi"; flake = false; };
    makemeahanzi-src = { url = "github:skishore/makemeahanzi"; flake = false; };
    animcjk-src = { url = "github:parsimonhi/animCJK"; flake = false; };
    kage-engine-src = { url = "github:HowardZorn/kage-engine"; flake = false; };
  };

  outputs = {
    self, nixpkgs, flake-utils, uv2nix, pyproject-nix, pyproject-build-systems,
    rime-wubi-src, makemeahanzi-src, animcjk-src, kage-engine-src,
  }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = import nixpkgs {
          inherit system;
        };

        haxe = pkgs.stdenv.mkDerivation rec {
          pname = "haxe";
          version = "4.3.7";

          src = pkgs.fetchurl {
            url = "https://github.com/HaxeFoundation/haxe/releases/download/${version}/haxe-${version}-osx.tar.gz";
            hash = "sha256-HTVcsovCV4SzOszgI8rrKNUMyxTpUxNKYriJaXlH79w=";
          };

          sourceRoot = ".";
          dontConfigure = true;
          dontBuild = true;

          installPhase = ''
            mkdir -p $out/bin $out/lib/haxe
            dir=$(ls -d haxe_*)
            install -m755 $dir/haxe $out/bin/haxe
            install -m755 $dir/haxelib $out/bin/haxelib
            cp -r $dir/std $out/lib/haxe/
          '';

          postFixup = ''
            wrapProgram $out/bin/haxe \
              --set HAXE_STD_PATH "$out/lib/haxe/std"
          '';

          nativeBuildInputs = [ pkgs.makeWrapper ];
        };

        python = pkgs.python312;
        workspace = uv2nix.lib.workspace.loadWorkspace {
          workspaceRoot = ./.;
        };

        pyprojectOverlay = workspace.mkPyprojectOverlay {
          sourcePreference = "wheel";
        };

        # Attach passthru.tests for ruff and ty checks
        pyprojectOverrides = final: prev: {
          triewubi = prev.triewubi.overrideAttrs (old: {
            passthru = old.passthru // {
              tests = (old.passthru.tests or { }) // {
                ruff-format = pkgs.runCommand "ruff-format" { nativeBuildInputs = [ pkgs.ruff ]; } ''
                  export RUFF_CACHE_DIR=$(mktemp -d)
                  ruff format --check ${self}/triewubi/
                  touch $out
                '';
                ruff-check = pkgs.runCommand "ruff-check" { nativeBuildInputs = [ pkgs.ruff ]; } ''
                  export RUFF_CACHE_DIR=$(mktemp -d)
                  ruff check ${self}/triewubi/
                  touch $out
                '';
                ty-check =
                  let
                    venv = final.mkVirtualEnv "triewubi-typing-env" workspace.deps.default;
                  in
                  pkgs.runCommand "ty-check" { nativeBuildInputs = [ pkgs.ty venv ]; } ''
                    export XDG_CACHE_HOME=$(mktemp -d)
                    ty check --project ${self} --python ${venv}/bin/python ${self}/triewubi/
                    touch $out
                  '';
              };
            };
          });
        };

        pythonSet = (pkgs.callPackage pyproject-nix.build.packages {
          inherit python;
        }).overrideScope (
          nixpkgs.lib.composeManyExtensions [
            pyproject-build-systems.overlays.default
            pyprojectOverlay
            pyprojectOverrides
          ]
        );

        editableOverlay = workspace.mkEditablePyprojectOverlay {
          root = "$REPO_ROOT";
        };

        editableHatchling = final: prev: {
          triewubi = prev.triewubi.overrideAttrs (old: {
            nativeBuildInputs =
              old.nativeBuildInputs
              ++ final.resolveBuildSystem {
                editables = [ ];
              };
          });
        };

        editablePythonSet = pythonSet.overrideScope (
          nixpkgs.lib.composeManyExtensions [
            editableOverlay
            editableHatchling
          ]
        );

        pythonEnv = pythonSet.mkVirtualEnv "triewubi" workspace.deps.default;

        # Assemble flake inputs into a directory layout matching what TRIEWUBI_SOURCES expects.
        # Build commands (merge-graphics, build-glyphwiki, etc.) use this via the env var.
        triewubi-sources = pkgs.runCommand "triewubi-sources" {} ''
          mkdir -p $out/rime-wubi $out/makemeahanzi $out/animCJK $out/kage-engine
          ln -s ${rime-wubi-src}/* $out/rime-wubi/
          ln -s ${makemeahanzi-src}/* $out/makemeahanzi/
          ln -s ${animcjk-src}/* $out/animCJK/
          ln -s ${kage-engine-src}/* $out/kage-engine/
        '';
      in
      {
        packages = {
          default = pythonEnv;
          sources = triewubi-sources;
        };

        checks = pythonSet.triewubi.passthru.tests;

        devShells.default = pkgs.mkShell {
          buildInputs = [
            (editablePythonSet.mkVirtualEnv "triewubi" workspace.deps.all)
            pkgs.uv
            pkgs.ruff
            pkgs.ty
            pkgs.nodejs
            pkgs.docker-compose
            haxe
          ];
          env = {
            UV_NO_SYNC = "1";
            UV_PYTHON = python.interpreter;
            UV_PYTHON_DOWNLOADS = "never";
            TRIEWUBI_SOURCES = "${triewubi-sources}";
          };
          shellHook = ''
            export REPO_ROOT=$(pwd)
          '';
        };
      });
}
