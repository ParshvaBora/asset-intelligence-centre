#!/bin/bash
cd "$(dirname "$0")" || exit 1
PY=./.venv/bin/python; [ -x "$PY" ] || PY=python3
"$PY" -B launch/verify_privacy.py
read -n 1 -s -r -p "Press any key to close"
