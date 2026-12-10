#!/bin/bash
# One-time setup (macOS). Creates a local virtual environment; installs only openpyxl from PyPI.
cd "$(dirname "$0")" || exit 1
python3 -m venv .venv && ./.venv/bin/pip install --disable-pip-version-check -r requirements.txt && \
  echo "Setup complete. Double-click start_mac.command to run." || echo "Setup failed - see messages above."
read -n 1 -s -r -p "Press any key to close"
