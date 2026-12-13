#!/bin/bash
# После scp/rsync каталог avito/ может стать 700 — nginx (www-data) не отдаёт /static/.
set -euo pipefail
APP_DIR="${APP_DIR:-/opt/avito_tires_parser}"
chmod 755 "$APP_DIR/avito" "$APP_DIR/avito/photo_v2"
if [ -d "$APP_DIR/avito/photo_v2/static" ]; then
  find "$APP_DIR/avito/photo_v2/static" -type f -exec chmod 644 {} \;
  find "$APP_DIR/avito/photo_v2/static" -type d -exec chmod 755 {} \;
fi
echo "OK: photo UI paths readable for nginx"
