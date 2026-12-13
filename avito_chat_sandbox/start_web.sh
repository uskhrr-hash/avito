#!/bin/bash
set -euo pipefail
ROOT=/opt/avito_tires_parser
cd "$ROOT"
export PYTHONPATH="$ROOT"
export FLASK_DEBUG=0
export AVITO_CHAT_PORT="${AVITO_CHAT_PORT:-5055}"
PY="$ROOT/.venv/bin/python3"
if [[ ! -x "$PY" ]]; then
  PY=python3
fi
echo "using $PY"
"$PY" -c "import flask; print('flask_ok')"
pkill -f 'avito_chat_sandbox/web_app.py' 2>/dev/null || true
sleep 0.5
nohup "$PY" avito_chat_sandbox/web_app.py >/tmp/avito_chat_sandbox.log 2>&1 &
sleep 1
curl -sS "http://127.0.0.1:${AVITO_CHAT_PORT}/ping" || true
echo
tail -n 20 /tmp/avito_chat_sandbox.log || true
