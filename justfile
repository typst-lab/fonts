set shell := ["zsh", "-cu"]

default: check

# Show upstream versions and selected assets without downloading font binaries.
plan:
    uv run --python 3.13 --script scripts/sync-fonts.py --dry-run

# Download the managed official font set into this repository.
sync-fonts:
    uv run --python 3.13 --script scripts/sync-fonts.py

# Run the lightweight local checks used by CI.
check:
    uvx ruff check scripts/sync-fonts.py
    uvx ruff format --check scripts/sync-fonts.py
    uvx prek run --all-files
