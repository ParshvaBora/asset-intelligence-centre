#!/bin/bash
# Starts the private analytics app on http://127.0.0.1 (this computer only) inside a macOS network sandbox.
cd "$(dirname "$0")" || exit 1
PY=./.venv/bin/python; [ -x "$PY" ] || PY=python3
"$PY" -B launch/run.py "$@"
