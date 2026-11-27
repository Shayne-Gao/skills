#!/bin/bash
set -euo pipefail
ROOT="$(dirname "$(dirname "$0")")"
PYTHON="${PYTHON:-python3}"
if ! "$PYTHON" -c 'import sys; assert sys.version_info >= (3,10)' >/dev/null 2>&1; then
  if command -v uv >/dev/null 2>&1; then
    uv python install 3.11
    PYTHON="$(uv python find 3.11)"
  elif command -v brew >/dev/null 2>&1; then
    brew install python@3.11
    PYTHON="$(brew --prefix python@3.11)/bin/python3.11"
  else
    echo "Install Python 3.11 from https://www.python.org/downloads/macos/ first."
    exit 1
  fi
fi
"$PYTHON" "$ROOT/scripts/install.py" --clip "$@"
