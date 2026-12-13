#!/usr/bin/env python3
"""Smoke: secrets + stock lookup + bot replies for known articles."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from avito_chat_sandbox import llm
from avito_chat_sandbox.bot import BotCore
from avito_chat_sandbox import stock_lookup


def main() -> int:
    key, base, model = llm.resolve_llm_config()
    print("key_ok", bool(key), "len", len(key))
    print("base", base)
    print("model", model)
    db = stock_lookup.resolve_db_path()
    print("stock_db", db)
    if not key:
        print("FAIL: no deepseek key", file=sys.stderr)
        return 1
    if not db:
        print("FAIL: no stock db", file=sys.stderr)
        return 1

    samples = (
        "10140",   # УШК Интернациональная (не md/pg)
        "7135",    # только УШК Менделеева
        "14482",   # только УШК Пугачева
        "17208",   # оба md+pg (+ другие УШК)
        "100407",  # под заказ, без УШК
    )
    for art in samples:
        fact = stock_lookup.build_stock_fact(art)
        print(f"--- card {art} status={fact.status} addresses={fact.addresses} ---")
        print(fact.card_text)
        print()

    bot = BotCore()
    cases = [
        ("7135", "есть в наличии?"),
        ("14482", "есть в наличии?"),
        ("10140", "есть в наличии?"),
        ("100407", "есть в наличии?"),
        ("100407", "Здравствуйте! Ещё продаёте?"),
    ]
    for art, msg in cases:
        resp = bot.reply(msg, article=art)
        print(f"=== art={art} | {msg}")
        print("reply:", resp.reply)
        print("escalate:", resp.escalate, "|", resp.reason)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
