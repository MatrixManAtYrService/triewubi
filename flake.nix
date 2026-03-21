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
  };

  outputs = { self, nixpkgs, flake-utils, uv2nix, pyproject-nix, pyproject-build-systems }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = import nixpkgs {
          inherit system;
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
      in
      {
        packages = {
          default = pythonEnv;
        };

        checks = pythonSet.triewubi.passthru.tests;

        devShells.default = pkgs.mkShell {
          buildInputs = [
            (editablePythonSet.mkVirtualEnv "triewubi" workspace.deps.all)
            pkgs.uv
            pkgs.ruff
            pkgs.ty
            pkgs.nodejs
          ];
          env = {
            UV_NO_SYNC = "1";
            UV_PYTHON = python.interpreter;
            UV_PYTHON_DOWNLOADS = "never";
          };
          shellHook = ''
            export REPO_ROOT=$(pwd)
          '';
        };
      });
}
