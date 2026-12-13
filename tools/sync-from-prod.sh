#!/bin/bash
# Односторонний перенос кода с прода в локальный клон (без секретов, data, мусора).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOST="${AVITO_SSH_HOST:-root@185.198.152.108}"
REMOTE="${AVITO_REMOTE_DIR:-/opt/avito_tires_parser}"

cd "$ROOT"
rsync -rlptzv \
  --exclude .git \
  --exclude .venv \
  --exclude venv \
  --exclude __pycache__ \
  --exclude secrets.local.yaml \
  --exclude config.local.yaml \
  --exclude 'data/*' \
  --exclude logs \
  --exclude output \
  --exclude '.bak' \
  --exclude backup \
  --exclude '*.bak' \
  --exclude '*.bak-*' \
  --exclude '_tmp_*' \
  --exclude '_bak_*' \
  "$HOST:$REMOTE/" .

echo "OK: synced from $HOST:$REMOTE into $ROOT"
echo "Next: git status → commit → push → deploy/update-on-server.sh on VPS"