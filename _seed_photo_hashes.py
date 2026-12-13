#!/usr/bin/env python3
"""
One-shot: seed avito_sync_state.last_photo_hash for all photo_updates candidates.

Uses listing_content_fingerprint (same as build_autoload / filter_photo_update_rows).
Does NOT call Avito API or write/upload XML.

Candidates = listings with avito_id + photos OK for photo_updates
(article path OR model/shinaufa path — same as local photo_urls_ok_for_avito_update).
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from avito.build_listings import listing_content_fingerprint
from avito.config import load_config
from avito.photos import (
    is_avito_hosted_photo_urls,
    photo_urls_look_like_article,
)
from avito.stock_db import (
    get_meta,
    load_listings,
    mark_sync_photos,
    set_meta,
    stock_connection,
    sync_state_count,
)

try:
    from avito.photos import photo_urls_look_like_model as _photos_look_like_model
except ImportError:  # older prod photos.py
    _photos_look_like_model = None  # type: ignore[assignment]

try:
    from avito.photos import photo_urls_ok_for_avito_update as _photos_ok_live
except ImportError:
    _photos_ok_live = None  # type: ignore[assignment]


def _looks_like_model(photos: str) -> bool:
    """Fallback matching local avito.photos.photo_urls_look_like_model."""
    if _photos_look_like_model is not None:
        return bool(_photos_look_like_model(photos))
    text = str(photos or "").strip()
    if not text or is_avito_hosted_photo_urls(text):
        return False
    first = text.split("|")[0].strip()
    low = first.lower()
    if "/images/large/tyres/" in low or "/images/small/tyres/" in low:
        return True
    if any(
        x in low
        for x in (
            "/photos/md/",
            "/photos/pg/",
            "/photos/contributors/",
            "/photos/sc/",
        )
    ):
        return False
    if "/photos/" not in low:
        return False
    tail = first.split("/photos/", 1)[-1]
    return bool(tail) and "/" not in tail


def photo_update_candidate(photo_urls: str, article_id: str) -> bool:
    """
    Prefer live photo_urls_ok only when it already includes model photos.
    On older prod (article-only ok), expand to article OR model/shinaufa.
    """
    art_ok = photo_urls_look_like_article(photo_urls, article_id)
    model_ok = _looks_like_model(photo_urls)
    if _photos_ok_live is not None:
        live_ok = bool(_photos_ok_live(photo_urls, article_id))
        # If live already accepts model rows, trust it; else OR in model.
        if live_ok or model_ok:
            return True
        return False
    return art_ok or model_ok


def _count_hashes(conn) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM avito_sync_state "
        "WHERE TRIM(COALESCE(last_photo_hash, '')) != ''"
    ).fetchone()
    return int(row["n"] or 0)


def _backup_db(db_path: Path, stamp: str) -> Path:
    bak = db_path.with_name(f"{db_path.name}.bak-photo-hash-seed-{stamp}")
    shutil.copy2(db_path, bak)
    return bak


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--config",
        type=Path,
        default=Path("config.yaml"),
        help="path to config.yaml (default: ./config.yaml)",
    )
    ap.add_argument(
        "--no-backup",
        action="store_true",
        help="skip DB backup (default: copy to *.bak-photo-hash-seed-*)",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="compute/report only; do not write hashes",
    )
    ap.add_argument(
        "--all-with-photos",
        action="store_true",
        help="seed every listing with avito_id + non-empty photo_urls (ignore OK filter)",
    )
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    db_path = Path(cfg.stock_db.path)
    if not db_path.is_absolute():
        db_path = Path.cwd() / db_path

    if not args.no_backup:
        if not db_path.is_file():
            print("missing_db", db_path, file=sys.stderr)
            return 1
        bak = _backup_db(db_path, stamp)
        print("backup", bak)

    with stock_connection(cfg.stock_db.path, schema_path=cfg.stock_db.schema_sql) as conn:
        before_hashes = _count_hashes(conn)
        before_state = sync_state_count(conn)
        listings = load_listings(conn)
        listings_n = len(listings)
        with_avito = 0
        candidates = []
        skipped_bad_photos = 0
        article_ok_n = 0
        model_ok_n = 0
        live_ok_n = 0
        for row in listings:
            aid = str(row.avito_id or "").strip()
            if not aid:
                continue
            with_avito += 1
            p = str(row.photo_urls or "")
            a_ok = photo_urls_look_like_article(p, row.article_id)
            m_ok = _looks_like_model(p)
            if a_ok:
                article_ok_n += 1
            if m_ok:
                model_ok_n += 1
            if _photos_ok_live is not None and _photos_ok_live(p, row.article_id):
                live_ok_n += 1
            if args.all_with_photos:
                if not p.strip() or is_avito_hosted_photo_urls(p):
                    skipped_bad_photos += 1
                    continue
            elif not photo_update_candidate(p, row.article_id):
                skipped_bad_photos += 1
                continue
            candidates.append(row)

        marks: list[tuple[str, str, str, str]] = []
        for row in candidates:
            aid = str(row.avito_id or "").strip()
            marks.append(
                (
                    aid,
                    row.listing_id,
                    row.article_id,
                    listing_content_fingerprint(row),
                )
            )

        print("listings", listings_n)
        print("with_avito_id", with_avito)
        print("live_photo_ok", live_ok_n)
        print("article_photo_ok", article_ok_n)
        print("model_photo_ok", model_ok_n)
        print("skipped_bad_photos", skipped_bad_photos)
        print("candidates", len(candidates))
        print("sync_state_before", before_state)
        print("photo_hashes_before", before_hashes)
        print("marks", len(marks))
        print(
            "photos_ok_includes_model",
            _photos_look_like_model is not None,
        )

        if args.dry_run:
            print("dry_run", 1)
            return 0

        n = mark_sync_photos(conn, marks)
        iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        set_meta(conn, "avito_sync_photo_hash_seeded_at", iso)
        set_meta(conn, "avito_sync_photo_hash_seed_count", str(n))
        conn.commit()

        after_hashes = _count_hashes(conn)
        after_state = sync_state_count(conn)
        print("marked", n)
        print("sync_state_after", after_state)
        print("photo_hashes_after", after_hashes)
        print("seeded_at", get_meta(conn, "avito_sync_photo_hash_seeded_at"))
        print("gap_candidates_minus_hashes", max(0, len(candidates) - after_hashes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
