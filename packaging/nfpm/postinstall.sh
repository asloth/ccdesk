#!/bin/sh
set -eu

VENV="/opt/ccdesk/venv"
CONSTRAINTS="/opt/ccdesk/constraints.txt"
WHEEL_PTR="/opt/ccdesk/WHEEL"

if [ ! -r "$WHEEL_PTR" ]; then
  echo "ccdesk postinstall: missing $WHEEL_PTR" >&2
  exit 1
fi
WHEEL=$(cat "$WHEEL_PTR")
if [ -z "$WHEEL" ] || [ ! -f "$WHEEL" ]; then
  echo "ccdesk postinstall: wheel '$WHEEL' not found" >&2
  exit 1
fi

# Recreate the venv if missing or if the system python3 changed underneath it
if [ ! -x "$VENV/bin/python" ] || ! "$VENV/bin/python" -c "import sys" >/dev/null 2>&1; then
  rm -rf "$VENV"
  python3 -m venv "$VENV"
fi

"$VENV/bin/pip" install --quiet --disable-pip-version-check --upgrade --force-reinstall --no-cache-dir -c "$CONSTRAINTS" "$WHEEL"
