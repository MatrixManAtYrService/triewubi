---
name: Use nix develop for Python
description: Always use `nix develop --command ...` to access the Python environment, not `uv run`
type: feedback
---

Use `nix develop --command ...` to run Python commands, not `uv run`. The project uses a nix flake for its dev environment.
