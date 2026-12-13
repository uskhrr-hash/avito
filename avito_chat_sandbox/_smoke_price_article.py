#!/usr/bin/env python3
"""Smoke: price without article, then bare 149898 (incl. polluted sticky)."""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from avito_chat_sandbox import llm, stock_lookup
from avito_chat_sandbox.bot import BotCore


def post(payload: dict) -> dict:
    req = urllib.request.Request(
        "http://127.0.0.1:5055/api/chat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode())


def main() -> int:
    llm.load_env()
    assert stock_lookup.is_price_question("сколько говоришь стоит?")
    fact = stock_lookup.build_stock_fact("149898")
    print("149898 found", fact.found, "price", fact.price)
    assert fact.found

    bot = BotCore()
    r1 = bot.reply("сколько говоришь стоит?")
    print("=== TURN1 ===")
    print("reply:", r1.reply)
    print("escalate:", r1.escalate, "|", r1.reason)
    print("article:", repr(r1.article))
    assert "снимке" not in (r1.reply or "").lower()
    assert "не найден" not in (r1.reason or "").lower()
    assert not r1.escalate

    hist = [
        {"role": "user", "content": "сколько говоришь стоит?"},
        {"role": "assistant", "content": r1.reply},
    ]
    r2 = bot.reply("149898", history=hist, article="6990")
    print("=== TURN2 polluted sticky ===")
    print("reply:", r2.reply)
    print("escalate:", r2.escalate, "|", r2.reason)
    print("article:", repr(r2.article))
    assert r2.article == "149898"
    assert r2.stock_card and "не найден" not in r2.stock_card
    assert "6990" in (r2.reply + (r2.stock_card or ""))

    h1 = post({"message": "сколько говоришь стоит?", "history": []})
    print("=== HTTP TURN1 ===")
    print({k: h1.get(k) for k in ("reply", "escalate", "reason", "article")})
    assert "снимке" not in (h1.get("reply") or "").lower()
    assert not h1.get("escalate")

    h2 = post(
        {
            "message": "149898",
            "history": [
                {"role": "user", "content": "сколько говоришь стоит?"},
                {"role": "assistant", "content": h1["reply"]},
            ],
            "article": "6990",
        }
    )
    print("=== HTTP TURN2 ===")
    print({k: h2.get(k) for k in ("reply", "escalate", "reason", "article")})
    assert h2.get("article") == "149898"
    assert "6990" in (h2.get("reply") or "")

    print("SMOKE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
