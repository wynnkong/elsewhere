#!/bin/bash
cd "$(dirname "$0")"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin"
command -v uv >/dev/null || { echo "Install uv first: brew install uv"; read -r; exit 1; }
uv run --python 3.13 LocationChanger.py
