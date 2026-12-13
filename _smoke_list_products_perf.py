#!/usr/bin/env python3
"""Smoke: list_products SQL+pagination is fast and shape-compatible."""
from __future__ import annotations

import time
from pathlib import Path

from avito.photo_upload.settings import load_photo_upload_runtime
from avito.photo_upload import service as svc


def main() -> None:
    rt = load_photo_upload_runtime(config_path=Path("config.yaml"))
    svc.invalidate_photo_index_cache()

    cases = [
        ("default", {"limit": 300}),
        ("q", {"query": "nokian", "limit": 300}),
        ("manual", {"only_manual": True, "limit": 300}),
        ("has1", {"has_photos": "1", "limit": 300}),
        ("has0", {"has_photos": "0", "limit": 300}),
    ]

    first_total = None
    for name, kwargs in cases:
        t0 = time.perf_counter()
        items, total = svc.list_products(rt, **kwargs)
        dt = (time.perf_counter() - t0) * 1000
        assert isinstance(items, list)
        assert isinstance(total, int)
        assert total >= len(items)
        if name == "default":
            first_total = total
        if items:
            row = items[0]
            for key in (
                "article",
                "nomenclature",
                "incoming",
                "photo_count",
                "folders",
                "mtime",
                "manual_price",
                "calculated_price",
                "price_rule",
                "effective_price",
                "has_photos",
            ):
                assert key in row, key
        print(f"{name}: {dt:.1f}ms items={len(items)} total={total}")

    t0 = time.perf_counter()
    items2, total2 = svc.list_products(rt, limit=300)
    dt2 = (time.perf_counter() - t0) * 1000
    print(f"default_cached: {dt2:.1f}ms items={len(items2)} total={total2}")
    assert first_total is None or total2 == first_total
    print("OK")


if __name__ == "__main__":
    main()
