#!/bin/sh
set -eu

# On RPM upgrades $1 is "1" (upgrade) and "0" (full uninstall).
# On DEB upgrades $1 is "upgrade"; only remove venv on "remove" or "purge".
# (/usr/bin/ccdesk, /opt/ccdesk/wheels/*, and /opt/ccdesk/constraints.txt are package-owned.)
case "${1:-}" in
  upgrade|1)
    exit 0
    ;;
esac

rm -rf /opt/ccdesk/venv
