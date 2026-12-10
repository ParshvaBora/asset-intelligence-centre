#!/bin/bash
# Synthetic demo data only (separate database). Never mixes with company data.
cd "$(dirname "$0")" || exit 1
PY=./.venv/bin/python; [ -x "$PY" ] || PY=python3
"$PY" -B launch/run.py --demo "$@"
