#!/bin/bash
# Public equipment research: separate sandboxed process that cannot read company data folders.
cd "$(dirname "$0")" || exit 1
PY=./.venv/bin/python; [ -x "$PY" ] || PY=python3
"$PY" -B launch/research_launch.py "$@"
read -n 1 -s -r -p "Press any key to close"
