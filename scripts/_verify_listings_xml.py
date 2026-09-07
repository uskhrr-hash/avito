#!/usr/bin/env python3
from pathlib import Path
from xml.etree import ElementTree as ET

from avito.autoload_xml import count_ads_in_xml
from avito.stock_db import load_avito_ids_map, load_listings, stock_connection

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    with stock_connection(
        ROOT / "data" / "avito_stock.db",
        schema_path=ROOT / "sql" / "avito_stock_sqlite.sql",
    ) as conn:
        rows = load_listings(conn)
        ids = load_avito_ids_map(conn)

    print(
        "listings",
        len(rows),
        "avito",
        sum(1 for r in rows if r.avito_id),
        "photos",
        sum(1 for r in rows if r.photo_urls),
        "multi",
        sum(1 for r in rows if r.multi_name),
    )
    print(
        "avito_ids_table",
        len(ids),
        "underscore",
        sum(1 for k in ids if "_" in k),
    )
    sample = next(
        (r.photo_urls for r in rows if "shinaufa.ru" in (r.photo_urls or "")),
        "",
    )
    print(
        "sample_shinaufa",
        (sample.split("|")[0].strip() if sample else "NONE")[:140],
    )

    for name in (
        "input/autoload_new.xml",
        "input/autoload_photo_updates.xml",
        "/var/www/avito-feed/feeds/autoload.xml",
    ):
        p = Path(name)
        print(
            name,
            "ads",
            count_ads_in_xml(p) if p.is_file() else "missing",
            "size",
            p.stat().st_size if p.is_file() else 0,
        )

    tree = ET.parse(ROOT / "input" / "autoload_new.xml")
    ads = tree.getroot().findall("Ad")
    mn = sum(1 for a in ads if a.findtext("MultiName"))
    mi = sum(1 for a in ads if a.findtext("MultiItem"))
    qty = sum(
        1
        for a in ads
        if (a.findtext("Quantity") or "").strip() == "за 1 шт."
    )
    print(
        "new.xml",
        f"MultiName={mn}/{len(ads)}",
        f"MultiItem={mi}/{len(ads)}",
        f"Quantity={qty}/{len(ads)}",
    )
    if ads:
        print("qty_sample", repr(ads[0].findtext("Quantity")))
        print("multi_sample", ads[0].findtext("MultiName"))

    for line in (ROOT / "config.yaml").read_text(encoding="utf-8").splitlines():
        if "new_listings_feed" in line or "photo_updates_feed" in line:
            print(line.strip())

    daily = (ROOT / "deploy" / "run-daily.sh").read_text(encoding="utf-8")
    print("daily_needs_xlsx_feeds", "autoload_new.xlsx" in daily)


if __name__ == "__main__":
    main()
