#!/bin/bash
set -euo pipefail
HOST="${AVITO_SSH_HOST:-root@185.198.152.108}"
ssh -o BatchMode=yes "$HOST" 'cd /opt/avito_tires_parser && bash deploy/update-on-server.sh'