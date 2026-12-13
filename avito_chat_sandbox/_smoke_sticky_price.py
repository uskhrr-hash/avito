# -*- coding: utf-8 -*-
"""Smoke: brand+size → article sticky → «почем?» uses that article."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LAB = ROOT.parent
if str(LAB) not in sys.path:
    sys.path.insert(0, str(LAB))

from avito_chat_sandbox import stock_lookup as s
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
    bot = BotCore()
    hist: list[dict[str, str]] = []

    r1 = bot.reply("у вас етсь Bars 205/60/16 ?", history=hist)
    _dump("T1", r1)
    hist += [
        {"role": "user", "content": "у вас етсь Bars 205/60/16 ?"},
        {"role": "assistant", "content": r1.reply},
    ]
    assert r1.escalate is False
    assert "лето" in r1.reply.lower() or "зима" in r1.reply.lower()

    r2 = bot.reply("лето", history=hist)
    _dump("T2", r2)
    hist += [
        {"role": "user", "content": "лето"},
        {"role": "assistant", "content": r2.reply},
    ]
    assert r2.article == "79793", f"expected sticky article 79793, got {r2.article!r}"
    assert "79793" in (r2.reply or "")
    assert "артикул" not in (r2.reply or "").lower() or "арт." in (r2.reply or "").lower()

    # History recovery without UI sticky param
    recovered = s.history_sticky_article(hist)
    print("RECOVERED", recovered)
    assert recovered == "79793", recovered

    r3 = bot.reply("почем?", history=hist)  # no article=
    _dump("T3", r3)
    assert "артикул" not in (r3.reply or "").lower() or "напишите" not in (
        r3.reply or ""
    ).lower(), r3.reply
    assert r3.article == "79793", r3.article
    low = (r3.reply or "").lower()
    assert any(x in low for x in ("цен", "₽", "руб", "стоит")), r3.reply

    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
