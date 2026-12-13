# -*- coding: utf-8 -*-
"""Smoke: labeled art > brand search; no season bleed; шипы re-search."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LAB = ROOT.parent
if str(LAB) not in sys.path:
    sys.path.insert(0, str(LAB))

from avito_chat_sandbox import tire_query as tq
from avito_chat_sandbox.bot import BotCore


def _dump(label: str, r) -> None:
    print(
        label,
        json.dumps(
            {
                "reply": (r.reply or "")[:400],
                "escalate": r.escalate,
                "reason": r.reason,
                "article": r.article,
            },
            ensure_ascii=False,
        ),
    )


def main() -> int:
    bot = BotCore()

    # 1) Labeled [арт. 13347] wins over brand+size (must not become 59880)
    msg = "а есть айкон 195 65 15 ?  [арт. 13347]"
    r1 = bot.reply(msg)
    _dump("LABELED13347", r1)
    assert r1.article == "13347", r1.article
    assert "59880" not in (r1.reply or "")
    assert "единственное совпадение арт. 59880" not in (r1.reason or "")
    assert "лето или зима" not in (r1.reply or "").lower()
    assert "налич" in (r1.reply or "").lower() or "заказ" in (r1.reply or "").lower()
    assert "13347" in (r1.reply or "") or r1.article == "13347"

    # 2) Season must not bleed from prior Pirelli «лето» into new Ikon query
    hist_bleed = [
        {"role": "user", "content": "пирелли на 16 есть"},
        {"role": "assistant", "content": "Pirelli R16 — лето или зима?"},
        {"role": "user", "content": "лето 205/55 R16"},
        {
            "role": "assistant",
            "content": "В выкладке есть варианты:\n• Pirelli … — арт. 13347",
        },
    ]
    q = tq.collect_tire_query("а есть айкон 195 65 15 ?", hist_bleed)
    print("NO_BLEED", tq.params_context(q), "season=", q.season_key)
    assert q.brand.startswith("Ikon"), q.brand
    assert q.season_key == "", q.season_key
    assert q.width == "195" and q.profile == "65" and q.diameter == "15"

    r2 = bot.reply("а есть айкон 195 65 15 ?", history=hist_bleed)
    _dump("IKON_NO_SEASON", r2)
    assert "лето или зима" in (r2.reply or "").lower() or "зима" in (r2.reply or "").lower()
    assert "59880" not in (r2.reply or "") or "лето или зима" in (r2.reply or "").lower()
    assert "единственное совпадение" not in (r2.reason or "")

    # 3) Full flow without art: clarify → лето → single summer hit OK
    hist2 = [
        {"role": "user", "content": "есть айкон 195 65 15?"},
        {"role": "assistant", "content": r2.reply},
    ]
    r3 = bot.reply("лето", history=hist2)
    _dump("IKON_SUMMER", r3)
    # Only one Ikon 195/65 R15 in snapshot — unique summer is fine
    if "59880" in (r3.reply or "") or r3.article == "59880":
        assert "единственное" in (r3.reason or "") or "налич" in (r3.reply or "").lower()

    # Multi brand example: Pirelli 205/55 R16 лето → list, not false unique
    r_p = bot.reply("пирелли 205 55 16 лето")
    _dump("PIRELLI_MULTI", r_p)
    assert "единственное совпадение" not in (r_p.reason or "")
    assert "несколько" in (r_p.reason or "") or "много" in (r_p.reason or "") or "вариант" in (
        r_p.reply or ""
    ).lower()

    # 4) Stud refine after summer hit context
    hist_stud = [
        {"role": "user", "content": "а есть айкон 195 65 15 ?"},
        {
            "role": "assistant",
            "content": "Ikon Autograph Eco 3 195/65 R15 95H (арт. 59880) — в наличии.",
        },
        {"role": "user", "content": "лето"},
        {
            "role": "assistant",
            "content": "Ikon Autograph Eco 3 195/65 R15 95H (арт. 59880) — в наличии.",
        },
    ]
    # Rebuild cleaner history matching live: brand+size then summer answer then шипы
    hist_stud = [
        {"role": "user", "content": "а есть айкон 195 65 15 ?"},
        {"role": "assistant", "content": "Ikon Tyres 195/65 R15 — лето или зима?"},
        {"role": "user", "content": "лето"},
        {
            "role": "assistant",
            "content": "Ikon Autograph Eco 3 195/65 R15 95H (арт. 59880) — в наличии.",
        },
    ]
    q_stud = tq.collect_tire_query("мне нужны шипы", hist_stud)
    print("STUD_Q", tq.params_context(q_stud), q_stud.season_key)
    assert q_stud.season_key == "stud", q_stud.season_key
    assert q_stud.brand.startswith("Ikon")
    assert q_stud.has_full_size

    r4 = bot.reply("мне нужны шипы", history=hist_stud, article="59880")
    _dump("STUDS_REFINE", r4)
    # Must not only say «это лето, шипов нет» about sticky 59880 via LLM
    low = (r4.reply or "").lower()
    assert "это летняя резина, шипов нет" not in low, r4.reply
    # Expect tire-search path: no studs in DB for this size, or a list if any appear
    assert (
        "шип" in low
        or "менеджер" in low
        or "арт." in low
        or "выкладк" in low
    ), r4.reply
    assert "поиск brand+size" in (r4.reason or "") or "шип" in (r4.reason or "") or "совпаден" in (
        r4.reason or ""
    ), r4.reason

    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
