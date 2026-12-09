#!/bin/sh
# Start PSE RIMAN from a checkout (venv in app/.venv).
cd "$(dirname "$0")" && exec ./.venv/bin/python main.py "$@"
