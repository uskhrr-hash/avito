#!/usr/bin/env bash
set -eu
cd /opt/avito_tires_parser
PY="${PY:-python3}"
LOG="logs/manual-brand-qty-$(date +%Y%m%d_%H%M%S).log"
{
echo "=== fix listings qty/brand ==="
"$PY" scripts/_fix_listings_qty_brand.py
echo "=== build_autoload ==="
"$PY" build_autoload.py
echo "=== publish (full replace, no-sync) ==="
"$PY" scripts/publish_avito_feed.py --no-sync --no-harvest-skip --full-catalog-replace
echo "=== feed check ==="
grep -c '<Brand>Nortec</Brand>' /var/www/avito-feed/feeds/autoload.xml || true
grep -c '<Brand>NorTec</Brand>' /var/www/avito-feed/feeds/autoload.xml || true
echo "=== trigger upload ==="
"$PY" scripts/_trigger_upload_check.py || true
echo "=== done ==="
} 2>&1 | tee -a "$LOG"
echo "log=$LOG"