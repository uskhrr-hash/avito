# -*- coding: utf-8 -*-
"""Smoke: DeepSeek brand normalize for misspellings (екогама → Yokohama)."""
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
    # Detection without LLM
    assert tq.residual_brand_hint("екогама 205 55 16") == "екогама"
    assert tq.residual_brand_hint("есть екогама 205 55 16?") == "екогама"
    assert tq.looks_like_unknown_brand_size_query("екогама 205 55 16")
    assert tq.looks_like_unknown_brand_size_query("екогама 195 65 15 есть")
    # Exact alias — no unknown-brand path
    assert not tq.looks_like_unknown_brand_size_query("yokohama 205/55 R16")
    assert tq.parse_brand("yokohama 205/55 R16")[0] == "Yokohama"

    brands = tq.allowed_brands()
    assert any(b.lower() == "yokohama" for b in brands), brands[:30]
    print("ALLOWED_n", len(brands), "has_Yokohama", "Yokohama" in brands)

    # Cheap phonetic (е→йо, г→х) before LLM
    tq.clear_llm_brand_cache()
    assert tq._cheap_alias_brand("екогама") == "Yokohama", tq._hint_variants("екогама")
    assert tq.resolve_brand_via_llm("екогама 205 55 16") == "Yokohama"

    # LLM path when cheap miss — mock chat_completion
    tq.clear_llm_brand_cache()
    calls = {"n": 0}

    def _fake(messages, *, temperature=0.2):
        calls["n"] += 1
        return '{"brand":"Yokohama"}'

    import avito_chat_sandbox.llm as llm_mod

    real_chat = llm_mod.chat_completion
    real_cheap = tq._cheap_alias_brand
    llm_mod.chat_completion = _fake  # type: ignore[assignment]
    tq._cheap_alias_brand = lambda _hint: None  # type: ignore[assignment]
    try:
        mapped = tq.resolve_brand_via_llm("екогама 205 55 16", use_cache=True)
        assert mapped == "Yokohama", mapped
        assert calls["n"] == 1
        mapped2 = tq.resolve_brand_via_llm("есть екогама 205 55 16?", use_cache=True)
        assert mapped2 == "Yokohama"
        assert calls["n"] == 1, "cache should skip second LLM call"

        # Restore cheap for bot integration checks
        tq._cheap_alias_brand = real_cheap  # type: ignore[assignment]
        tq.clear_llm_brand_cache()

        bot = BotCore()
        r1 = bot.reply("есть екогама 205 55 16?")
        _dump("ECOGAMA", r1)
        assert r1.escalate is False, r1
        assert "yokohama" in (r1.reply or "").lower() or "лето" in (r1.reply or "").lower()
        assert "артикул не найден" not in (r1.reply or "").lower()
        assert "какой бренд" not in (r1.reply or "").lower()

        r2 = bot.reply("екогама 195 65 15 есть")
        _dump("ECOGAMA2", r2)
        assert r2.escalate is False
        assert "артикул не найден" not in (r2.reply or "").lower()

        # Exact yokohama — alias path, no unknown-brand LLM
        n_before = calls["n"]
        q = tq.parse_tire_query("yokohama 205/55 R16")
        assert q.brand == "Yokohama"
        assert not tq.looks_like_unknown_brand_size_query("yokohama 205/55 R16")
        r3 = bot.reply("yokohama 205/55 R16 лето")
        _dump("EXACT_YOKO", r3)
        assert calls["n"] == n_before

        # Labeled art preferred over misspelled brand
        r4 = bot.reply("екогама 205 55 16 [арт. 13790]")
        _dump("LABELED_OVER_BRAND", r4)
        assert r4.article == "13790", r4.article
    finally:
        llm_mod.chat_completion = real_chat  # type: ignore[assignment]
        tq._cheap_alias_brand = real_cheap  # type: ignore[assignment]
        tq.clear_llm_brand_cache()

    # Live DeepSeek (optional — skips if no key)
    try:
        from avito_chat_sandbox.llm import resolve_llm_config

        key, _, _ = resolve_llm_config()
    except Exception:
        key = ""
    if key:
        tq.clear_llm_brand_cache()
        # Force LLM (disable cheap) to prove prompt maps екогама
        real_cheap2 = tq._cheap_alias_brand
        tq._cheap_alias_brand = lambda _hint: None  # type: ignore[assignment]
        try:
            live = tq.resolve_brand_via_llm("екогама 205 55 16", use_cache=False)
        finally:
            tq._cheap_alias_brand = real_cheap2  # type: ignore[assignment]
        print("LIVE_MAP", live)
        assert live == "Yokohama", live

        tq.clear_llm_brand_cache()
        bot = BotCore()
        r_live = bot.reply("есть екогама 205 55 16?")
        _dump("LIVE_ECOGAMA", r_live)
        assert r_live.escalate is False
        assert "артикул не найден" not in (r_live.reply or "").lower()
        assert "yokohama" in (r_live.reply or "").lower() or "лето" in (
            r_live.reply or ""
        ).lower()
    else:
        print("LIVE_SKIP no api key")

    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
