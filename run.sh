#!/usr/bin/env bash
# Runs Live Recording Editor from source (macOS / Linux). The first time it creates .venv and installs the dependencies.
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
fi
exec .venv/bin/python main.py "$@"
