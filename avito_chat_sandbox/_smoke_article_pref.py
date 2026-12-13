# -*- coding: utf-8 -*-
"""Smoke: labeled арт. preferred over bare leading digits."""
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


def main() -> None:
    msg = "74483 - есть в наличии?  [арт. 13790]"
    print("EXTRACT", s.extract_article(msg, prefer_message=True))
    print("CANDS", s.extract_article_candidates(msg, prefer_message=True))
    print("LABELED", s._articles_in_text(msg, labeled_only=True))
    m = s._ARTICLE_LABELED_RE.search(msg)
    print("LABEL_RE", None if not m else m.group(0), None if not m else m.group(1))

    bot = BotCore()
    r = bot.reply(msg)
    print(
        "REPLY",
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

    r2 = bot.reply("13790 есть в наличии?")
    print(
        "BARE13790",
        json.dumps(
            {"reply": r2.reply, "escalate": r2.escalate, "article": r2.article},
            ensure_ascii=False,
        ),
    )

    r3 = bot.reply("9999999 есть в наличии?")
    print(
        "UNKNOWN",
        json.dumps(
            {
                "reply": r3.reply,
                "escalate": r3.escalate,
                "reason": r3.reason,
                "article": r3.article,
            },
            ensure_ascii=False,
        ),
    )


if __name__ == "__main__":
    main()
