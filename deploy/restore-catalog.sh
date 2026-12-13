#!/bin/bash
# Полное восстановление каталога Avito (как manual-restore 2026-09-15):
# свежие остатки, полный XML (photo_updates_diff_only=false), force_full_sync, upload.
# Запуск: bash deploy/restore-catalog.sh
# Таймер: avito-restore-catalog.timer (каждые 29 дней)
set -euo pipefail
export TZ="${TZ:-Asia/Yekaterinburg}"

APP_DIR=/opt/avito_tires_parser
cd "$APP_DIR"

STAMP=$(date +%Y%m%d_%H%M%S)
PY="${APP_DIR}/.venv/bin/python"
LOG="${APP_DIR}/logs/manual-restore-${STAMP}.log"
LOCK_FILE="${APP_DIR}/logs/restore-catalog.lock"

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "$(date '+%F %T %Z') SKIP: restore уже идёт (lock $LOCK_FILE)" | tee -a "${APP_DIR}/logs/run.log"
  exit 0
fi

exec > >(tee -a "$LOG") 2>&1

echo "=== RESTORE START $STAMP ==="

if [ -f input/avito_feed_skip_ids.txt ]; then
  cp -a input/avito_feed_skip_ids.txt "input/avito_feed_skip_ids.txt.bak-${STAMP}"
  mv input/avito_feed_skip_ids.txt "input/avito_feed_skip_ids.txt.disabled-${STAMP}"
  echo "skip_ids disabled (backup: avito_feed_skip_ids.txt.bak-${STAMP})"
else
  echo "skip_ids file missing — merge without skip"
fi

cp -a config.yaml "config.yaml.bak-${STAMP}"
export RESTORE_CONFIG_BAK="config.yaml.bak-${STAMP}"
"$PY" - <<'PY'
from pathlib import Path
import os
import re
p = Path("config.yaml")
text = p.read_text(encoding="utf-8")
text2 = text
text2, n1 = re.subn(r"(\n  force_full_sync:\s*)false\b", r"\1true", text2, count=1)
text2, n2 = re.subn(
    r"(\n  photo_updates_diff_only:\s*)true\b",
    r"\1false",
    text2,
    count=1,
)
text2, n3 = re.subn(
    r"(\n  force_full_photo_updates:\s*)false\b",
    r"\1true",
    text2,
    count=1,
)
text2, n4 = re.subn(
    r"(\n  close_not_in_goods:\s*)true\b",
    r"\1false",
    text2,
    count=1,
)
if n1 == 0 and "force_full_sync: true" not in text2:
    raise SystemExit("force_full_sync not patched")
p.write_text(text2, encoding="utf-8")
print(
    "restore flags: force_full_sync=true, "
    f"photo_updates_diff_only=false ({n2}), force_full_photo_updates=true ({n3}), "
    f"close_not_in_goods=false ({n4})"
)
PY

echo "=== build_stock ==="
"$PY" build_stock.py

echo "=== compare_prices ==="
"$PY" compare_prices.py

if [ -f warm_shinaufa_photos.py ]; then
  echo "=== warm_shinaufa_photos ==="
  "$PY" warm_shinaufa_photos.py
fi

echo "=== build_autoload ==="
"$PY" build_autoload.py

echo "=== publish (full catalog, no harvest skip) ==="
FEED="/var/www/avito-feed/feeds/autoload.xml"
if [ -f "$FEED" ]; then
  cp -a "$FEED" "${FEED}.pre-restore-${STAMP}"
  echo "backup public feed -> autoload.xml.pre-restore-${STAMP}"
fi
# Сначала полный фид + upload (без 30+ мин API sync — остатки подтянет daily позже)
"$PY" scripts/publish_avito_feed.py --no-harvest-skip --full-catalog-replace --no-sync

"$PY" - <<'PY'
from pathlib import Path
import os
bak = Path(os.environ["RESTORE_CONFIG_BAK"])
p = Path("config.yaml")
if bak.is_file():
    p.write_text(bak.read_text(encoding="utf-8"), encoding="utf-8")
    print("config.yaml restored from", bak.name)
else:
    raise SystemExit(f"missing {bak}")
PY

if [ -f "input/avito_feed_skip_ids.txt.disabled-${STAMP}" ]; then
  cp -a "input/avito_feed_skip_ids.txt.bak-${STAMP}" input/avito_feed_skip_ids.txt
  echo "skip_ids restored from avito_feed_skip_ids.txt.bak-${STAMP}"
fi

echo "=== counts ==="
"$PY" - <<'PY'
from pathlib import Path
from xml.etree import ElementTree as ET
p = Path("/var/www/avito-feed/feeds/autoload.xml")
if p.is_file():
    n = len(ET.parse(p).getroot().findall("Ad"))
    print("autoload.xml ads", n, "bytes", p.stat().st_size)
for name in ("autoload_new.xml", "autoload_photo_updates.xml"):
    fp = Path("input") / name
    if fp.is_file():
        n = len(ET.parse(fp).getroot().findall("Ad"))
        print(name, n)
PY

echo "=== RESTORE DONE $STAMP log=$LOG ==="
