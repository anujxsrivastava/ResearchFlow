#!/usr/bin/env sh
# Double-click this file on a Mac. Starts the ResearchFlow CSV workspace. The first run sets everything up
# (needs Python 3.11 or newer, and internet once); later runs start in seconds.
set -e
cd "$(dirname "$0")"
PY=""
for c in python3.13 python3.12 python3.11 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    PY="$c"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.11 or newer is needed. Get it from https://www.python.org/downloads/ and run this again."
  exit 1
fi
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c "import sie" 2>/dev/null; then
  echo "First run: setting up. This takes a few minutes and needs internet once."
  [ -x .venv/bin/python ] || "$PY" -m venv .venv
  .venv/bin/python -m pip install --quiet -e ".[modeling]"
fi
exec .venv/bin/python -m sie.cli workspace serve
