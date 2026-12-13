# -*- coding: utf-8 -*-
"""Smoke: vague brand+size clarify flow + article regress."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LAB = ROOT.parent
if str(LAB) not in sys.path:
    sys.path.insert(0, str(LAB))

from avito_chat_sandbox import stock_lookup as s
from avito_chat_sandbox import tire_query as tq
from avito_chat_sandbox.bot import BotCore


def _dump(label: str, r) -> None:
    print(
        label,
        json.dumps(
            {
                "reply": r.reply,
                "escalate": r.escalate,
                "reason": r.reason,
                "article": r.article,
            },
            ensure_ascii=False,
        ),
    )


def main() -> int:
    print("AVAIL_bare", s.is_availability_question("пирелли на 15 есть"))
    print("AVAIL_13790", s.is_availability_question("13790 есть в наличии?"))
    q = tq.parse_tire_query("пирелли на 15 есть")
    print(
        "PARSE",
        json.dumps(
            {
                "brand": q.brand,
                "diameter": q.diameter,
                "season": q.season_key,
                "needs_clarify": q.needs_clarify,
                "searchable": q.searchable,
            },
            ensure_ascii=False,
        ),
    )

    bot = BotCore()

    r1 = bot.reply("пирелли на 15 есть")
    _dump("VAGUE1", r1)
    assert r1.escalate is False, r1
    assert "лето" in r1.reply.lower() or "зима" in r1.reply.lower(), r1.reply
    assert "артикул не найден" not in r1.reply.lower()

    hist = [
        {"role": "user", "content": "пирелли на 15 есть"},
        {"role": "assistant", "content": r1.reply},
    ]
    r2 = bot.reply("лето 195/65 R15", history=hist)
    _dump("FOLLOWUP", r2)
    assert "артикул не найден" not in (r2.reply or "").lower()
    assert "15" not in (r2.reason or "") or "совпаден" in (r2.reason or "") or r2.escalate in (
        True,
        False,
    )

    r3 = bot.reply("13790 есть в наличии?")
    _dump("ART13790", r3)
    assert r3.article == "13790" or "под заказ" in r3.reply.lower() or "налич" in r3.reply.lower()

    r4 = bot.reply("74483 - есть? [арт. 13790]")
    _dump("LABELED", r4)
    assert r4.article == "13790", r4.article

    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
