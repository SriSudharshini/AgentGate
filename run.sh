#!/usr/bin/env bash
# Linux and macOS. Same commands as run.bat: ./run.sh, ./run.sh demo, ./run.sh evaluate
set -euo pipefail
cd "$(dirname "$0")"
VENV="${AGENTGATE_VENV:-$HOME/.local/share/agentgate/venv}"
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
if ! cmp -s requirements.txt "$VENV/installed.txt"; then
  "$VENV/bin/python" -m pip install --disable-pip-version-check -r requirements.txt
  cp requirements.txt "$VENV/installed.txt"
fi
if [ $# -eq 0 ]; then set -- serve --open; fi
exec "$VENV/bin/python" -m workspace "$@"
