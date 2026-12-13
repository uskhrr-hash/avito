#!/usr/bin/env python3
"""Local smoke: site_catalog + BotCore channel=site against live shinaufa PG."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from urllib.parse import quote_plus

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DB_PHP = Path(r"C:\Users\1\Desktop\shinaufa\modules\database.php")


def main() -> int:
    text = DB_PHP.read_text(encoding="utf-8", errors="replace")
    m = re.search(
        r"new PDO\('pgsql:([^']+)'\s*,\s*'([^']+)'\s*,\s*'([^']+)'\)",
        text,
    )
    if not m:
        print("FAIL parse database.php")
        return 1
    parts = dict(x.split("=", 1) for x in m.group(1).split(";") if "=" in x)
    db = parts.get("dbname", "shinaufa")
    os.environ["SHINAUFA_PG_DSN"] = (
        f"postgresql://{quote_plus(m.group(2))}:{quote_plus(m.group(3))}"
        f"@185.250.44.140:5432/{quote_plus(db)}"
    )

    from avito_chat_sandbox import site_catalog
    from avito_chat_sandbox.bot import BotCore

    site_catalog.reset_default_provider()
    r = site_catalog.search_brand_size(
        brand="Yokohama",
        width=225,
        profile=65,
        diameter=17,
        season_key="summer",
        town="ufa",
        limit=5,
    )
    print("search_error", r.error)
    print("hits", len(r.hits))
    for h in r.hits[:5]:
        print(h.article, (h.title or "")[:55], h.price, h.status, "days", h.days)
    if not r.hits:
        return 2
    card = site_catalog.lookup_article(str(r.hits[0].article), town="ufa")
    print("card", card.article, card.status, card.price, card.days)

    bot = BotCore()
    resp = bot.reply("есть yokohama 225 65 17?", channel="site", town="ufa")
    print("bot1:", resp.reply)
    print("reason1:", resp.reason)
    hist = [
        {"role": "user", "content": "есть yokohama 225 65 17?"},
        {"role": "assistant", "content": resp.reply},
    ]
    resp2 = bot.reply("лето", channel="site", town="ufa", history=hist)
    print("bot2:", resp2.reply[:800])
    print("reason2:", resp2.reason)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
