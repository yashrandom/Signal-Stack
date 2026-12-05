#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
if [ ! -d .venv ]; then python3 -m venv .venv; fi
.venv/bin/python -m pip install -r requirements.txt
if [ ! -f .env ]; then cp .env.example .env; fi
echo 'Open http://127.0.0.1:8000 after the server starts.'
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
