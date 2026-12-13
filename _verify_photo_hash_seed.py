#!/usr/bin/env python3
"""Verify photo hash seed on prod."""
from __future__ import annotations

from pathlib import Path

from avito.build_listings import listing_content_fingerprint
from avito.config import load_config
from avito.photos import photo_urls_ok_for_avito_update
from avito.stock_db import (
    get_meta,
    load_listings,
    load_sync_state_map,
    stock_connection,
    sync_state_count,
)


def main() -> int:
    cfg = load_config(Path("config.yaml"))
    with stock_connection(cfg.stock_db.path, schema_path=cfg.stock_db.schema_sql) as conn:
        n_hash = conn.execute(
            "SELECT COUNT(*) AS n FROM avito_sync_state "
            "WHERE TRIM(COALESCE(last_photo_hash, '')) != ''"
        ).fetchone()["n"]
        print("photo_hashes", n_hash)
        print("sync_state", sync_state_count(conn))
        print("seeded_at", get_meta(conn, "avito_sync_photo_hash_seeded_at"))
        print("seed_count", get_meta(conn, "avito_sync_photo_hash_seed_count"))
        bak = sorted(Path("data").glob("avito_stock.db.bak-photo-hash-seed-*"))
        print("backups", [p.name for p in bak])
        listings = load_listings(conn)
        state = load_sync_state_map(conn)
        mismatch = 0
        missing = 0
        candidates = 0
        skipped = []
        for row in listings:
            aid = str(row.avito_id or "").strip()
            if not aid:
                continue
            if not photo_urls_ok_for_avito_update(row.photo_urls, row.article_id):
                skipped.append((aid, row.article_id, (row.photo_urls or "")[:120]))
                continue
            candidates += 1
            st = state.get(aid)
            if not st or not str(st.last_photo_hash or "").strip():
                missing += 1
                continue
            fp = listing_content_fingerprint(row)
            if fp != st.last_photo_hash:
                mismatch += 1
        print("candidates", candidates)
        print("missing_hash", missing)
        print("fp_mismatch", mismatch)
        print("skipped_n", len(skipped))
        for s in skipped[:10]:
            print("skipped", s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
