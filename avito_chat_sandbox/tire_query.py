# -*- coding: utf-8 -*-
"""Parse vague brand/size tire queries and search listings snapshot."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import stock_lookup

# Cyrillic / latin aliases → canonical brand as stored in listings.brand
_BRAND_ALIASES: dict[str, str] = {
    "пирелли": "Pirelli",
    "pirelli": "Pirelli",
    "мишлен": "Michelin",
    "michelin": "Michelin",
    "бриджстоун": "Bridgestone",
    "bridgestone": "Bridgestone",
    "ханкук": "Hankook",
    "hankook": "Hankook",
    "континенталь": "Continental",
    "континентал": "Continental",
    "continental": "Continental",
    "кордиант": "Cordiant",
    "cordiant": "Cordiant",
    "гудиер": "Goodyear",
    "goodyear": "Goodyear",
    "нокиан": "Ikon Tyres",
    "nokian": "Ikon Tyres",
    "айкон тайрс": "Ikon Tyres",
    "айкон": "Ikon Tyres",
    "икон тайрс": "Ikon Tyres",
    "икон": "Ikon Tyres",
    "ikon tyres": "Ikon Tyres",
    "ikontyres": "Ikon Tyres",
    "ikon": "Ikon Tyres",
    "iкон": "Ikon Tyres",  # latin i + cyrillic
    "аikon": "Ikon Tyres",
    "кама": "KAMA",
    "kama": "KAMA",
    "виати": "Viatti",
    "viatti": "Viatti",
    "гиславед": "Gislaved",
    "gislaved": "Gislaved",
    "матадор": "Matador",
    "matador": "Matador",
    "maxxis": "Maxxis",
    "макссис": "Maxxis",
    "максис": "Maxxis",
    "кумхо": "Kumho",
    "kumho": "Kumho",
    "нексен": "Nexen",
    "nexen": "Nexen",
    "triangle": "Triangle",
    "трайангл": "Triangle",
    "линглонг": "Linglong",
    "linglong": "Linglong",
    "sailun": "Sailun",
    "сейлун": "Sailun",
    "формула": "Formula",
    "formula": "Formula",
    "данлоп": "Dunlop",
    "dunlop": "Dunlop",
    "йокохама": "Yokohama",
    "yokohama": "Yokohama",
    "тойо": "Toyo",
    "toyo": "Toyo",
    "нитто": "Nitto",
    "nitto": "Nitto",
    "ландспайдер": "Landspider",
    "landspider": "Landspider",
    "aplus": "Aplus",
    "аплос": "Aplus",
    "hifly": "HiFly",
    "хифлай": "HiFly",
    "laufenn": "Laufenn",
    "лавфен": "Laufenn",
    "marshal": "Marshal",
    "маршал": "Marshal",
    "cooper": "Cooper",
    "купер": "Cooper",
}

# Accept 205/55/16, 205/55 R16, 205-55-16, and space-separated 205 55 16
_FULL_SIZE_RE = re.compile(
    r"(?<!\d)(\d{2,3})(?:\s*[/\-]\s*|\s+)(\d{2})(?:\s*[/\-]\s*|\s+)?R?\s*(\d{2})(?!\d)",
    re.IGNORECASE,
)
# Partial «195/65» or «195 65» without diameter (diameter may come from history)
_PARTIAL_SIZE_RE = re.compile(
    r"(?<!\d)(\d{2,3})(?:\s*[/\-]\s*|\s+)(\d{2})(?!\d)",
    re.IGNORECASE,
)
# «на 15», «R15», «диск 15»
_DIAMETER_RE = re.compile(
    r"(?:(?<!\w)на\s+(\d{2})(?!\d))"
    r"|(?:(?<![A-Za-z0-9])R\s*(\d{2})(?!\d))"
    r"|(?:диск(?:и|а)?\s+(\d{2})(?!\d))",
    re.IGNORECASE,
)
_SEASON_SUMMER_RE = re.compile(
    r"(летн\w*|лето|summer)",
    re.IGNORECASE,
)
_SEASON_WINTER_RE = re.compile(
    r"(зимн\w*|зима|winter|шип\w*|нешип\w*|липуч\w*)",
    re.IGNORECASE,
)
_STUD_RE = re.compile(r"(шип\w*|stud)", re.IGNORECASE)
_FRICTION_RE = re.compile(r"(нешип\w*|липуч\w*|friction)", re.IGNORECASE)
_CLARIFY_ASSIST_RE = re.compile(
    r"(лето\s*или\s*зима|полн\w*\s*размер|уточните.*размер)",
    re.IGNORECASE,
)

_LIST_LIMIT = 5
_SEARCH_CAP = 25

# Tokens stripped before treating residual text as a brand hint for LLM
_BRAND_HINT_STOP = frozenset(
    {
        "есть",
        "наличие",
        "наличии",
        "продаете",
        "продаёте",
        "продаете?",
        "шины",
        "шина",
        "резина",
        "резину",
        "лето",
        "зима",
        "летние",
        "зимние",
        "летняя",
        "зимняя",
        "шипы",
        "шип",
        "шипованные",
        "нешип",
        "липучка",
        "липучки",
        "на",
        "по",
        "для",
        "нужны",
        "нужна",
        "нужно",
        "мне",
        "еще",
        "ещё",
        "в",
        "и",
        "или",
        "ли",
        "под",
        "заказ",
        "размер",
        "размере",
        "диск",
        "диски",
        "summer",
        "winter",
        "stud",
        "tyre",
        "tyres",
        "tire",
        "tires",
        # greetings — otherwise «привет екогама» breaks cheap alias → Yokohama
        "привет",
        "здравствуйте",
        "здрасте",
        "здравствуй",
        "добрый",
        "день",
        "вечер",
        "утро",
        "hello",
        "hi",
        "hey",
    }
)

_llm_brand_cache: dict[str, Optional[str]] = {}


@dataclass
class TireQuery:
    brand: str = ""
    brand_display: str = ""
    width: str = ""
    profile: str = ""
    diameter: str = ""
    season_key: str = ""  # summer / winter / stud / friction / ""
    season_label: str = ""

    @property
    def has_full_size(self) -> bool:
        return bool(self.width and self.profile and self.diameter)

    @property
    def searchable(self) -> bool:
        return bool(self.brand and self.has_full_size and self.season_key)

    @property
    def needs_clarify(self) -> bool:
        if not self.brand:
            return False
        if not self.diameter and not self.has_full_size:
            return False
        return not self.searchable


@dataclass
class ListingHit:
    article: str
    brand: str
    model: str
    width: str
    profile: str
    diameter: str
    season: str
    title: str
    in_feed: bool


@dataclass
class TireSearchResult:
    hits: list[ListingHit] = field(default_factory=list)
    query: TireQuery = field(default_factory=TireQuery)
    error: str = ""


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower().replace("ё", "е"))


def parse_season(text: str) -> tuple[str, str]:
    """Return (season_key, human label) or ('', '')."""
    t = text or ""
    if not t.strip():
        return "", ""
    has_summer = bool(_SEASON_SUMMER_RE.search(t))
    has_winter = bool(_SEASON_WINTER_RE.search(t))
    if has_summer and not has_winter:
        return "summer", "лето"
    if _FRICTION_RE.search(t):
        return "friction", "зима (нешип)"
    if _STUD_RE.search(t) and re.search(r"шип", t, re.I):
        if not re.search(r"не\s*шип", t, re.I):
            return "stud", "зима (шип)"
    if has_winter:
        return "winter", "зима"
    return "", ""


def parse_full_size(text: str) -> tuple[str, str, str]:
    m = _FULL_SIZE_RE.search(text or "")
    if m:
        return m.group(1), m.group(2), m.group(3)
    # Partial width/profile only (diameter may arrive from history)
    m2 = _PARTIAL_SIZE_RE.search(text or "")
    if m2:
        return m2.group(1), m2.group(2), ""
    return "", "", ""


def parse_diameter(text: str) -> str:
    t = text or ""
    _w, _p, d = parse_full_size(t)
    if d:
        return d
    m = _DIAMETER_RE.search(t)
    if m:
        return next(g for g in m.groups() if g)
    return ""


def _brand_alias_hit(text: str) -> Optional[tuple[str, str]]:
    low = _norm(text)
    for alias in sorted(_BRAND_ALIASES.keys(), key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", low, flags=re.IGNORECASE):
            canon = _BRAND_ALIASES[alias]
            return canon, canon
    return None


def _load_db_brands(db_path: Optional[Path] = None) -> list[str]:
    path = db_path or stock_lookup.resolve_db_path()
    if not path:
        return []
    try:
        conn = stock_lookup._open_ro(path)
    except (OSError, sqlite3.Error):
        return []
    try:
        rows = conn.execute(
            "SELECT DISTINCT brand FROM listings WHERE TRIM(COALESCE(brand,'')) != ''"
        ).fetchall()
        return [str(r[0]).strip() for r in rows if r[0]]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


_brand_cache: Optional[list[str]] = None


def known_brands(*, refresh: bool = False) -> list[str]:
    global _brand_cache
    if _brand_cache is None or refresh:
        _brand_cache = _load_db_brands()
    return _brand_cache or []


def allowed_brands(*, db_path: Optional[Path] = None, refresh: bool = False) -> list[str]:
    """Canonical brand names for SQL / LLM allow-list (aliases ∪ DB)."""
    names: set[str] = set(_BRAND_ALIASES.values())
    db_list = known_brands(refresh=refresh) if db_path is None else _load_db_brands(db_path)
    for b in db_list:
        b = (b or "").strip()
        if b:
            names.add(b)
    return sorted(names, key=lambda s: s.lower())


def residual_brand_hint(text: str) -> str:
    """Alpha tokens left after stripping size/season/avail noise — likely brand misspelling."""
    t = text or ""
    t = _FULL_SIZE_RE.sub(" ", t)
    t = _PARTIAL_SIZE_RE.sub(" ", t)
    t = _DIAMETER_RE.sub(" ", t)
    t = re.sub(r"\[\s*арт\.?\s*[^\]]*\]", " ", t, flags=re.IGNORECASE)
    t = re.sub(
        r"(?:артикул|article|арт\.?)\s*[:=.]?\s*(?:md_|pg_)?\d{4,7}\b",
        " ",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"(?:md_|pg_)?\d{4,7}", " ", t, flags=re.IGNORECASE)
    t = re.sub(r"[^\w\s]+", " ", t, flags=re.UNICODE)
    tokens: list[str] = []
    for tok in _norm(t).split():
        if not tok or tok.isdigit():
            continue
        if re.fullmatch(r"r?\d{2}", tok):
            continue
        if tok in _BRAND_HINT_STOP:
            continue
        if len(tok) < 3:
            continue
        tokens.append(tok)
    return " ".join(tokens)


def looks_like_unknown_brand_size_query(
    text: str, *, db_path: Optional[Path] = None
) -> bool:
    """Size (or diameter) present, brand alias/DB miss, residual token looks like a brand."""
    q = parse_tire_query(text or "", db_path=db_path)
    if q.brand:
        return False
    if not (q.has_full_size or q.diameter):
        return False
    return bool(residual_brand_hint(text or ""))


def _hint_variants(hint: str) -> list[str]:
    """Cheap phonetic variants for Russian misspellings (е↔йо, г↔х)."""
    h = _norm(hint)
    if not h:
        return []
    cands = {h}
    if h.startswith("е") and len(h) > 2:
        cands.add("йо" + h[1:])
    if h.startswith("йо") and len(h) > 3:
        cands.add("е" + h[2:])
    for base in list(cands):
        for i, ch in enumerate(base):
            if ch == "г":
                cands.add(base[:i] + "х" + base[i + 1 :])
            elif ch == "х":
                cands.add(base[:i] + "г" + base[i + 1 :])
    return list(cands)


def _cheap_alias_brand(hint: str) -> Optional[str]:
    """Map hint via exact/near alias match without LLM."""
    if not hint:
        return None
    variants = set(_hint_variants(hint))
    # exact alias hit on any variant
    for v in variants:
        hit = _brand_alias_hit(v)
        if hit:
            return hit[0]
    # fuzzy against aliases
    try:
        import difflib
    except ImportError:
        return None
    best_alias = ""
    best_ratio = 0.0
    for alias in _BRAND_ALIASES:
        for v in variants:
            ratio = difflib.SequenceMatcher(None, v, alias).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_alias = alias
    if best_alias and best_ratio >= 0.72:
        return _BRAND_ALIASES[best_alias]
    return None


def _match_allowed_brand(name: str, allowed: list[str]) -> Optional[str]:
    raw = (name or "").strip()
    if not raw or raw.lower() in ("null", "none", "n/a", "-"):
        return None
    low = _norm(raw)
    for b in allowed:
        if _norm(b) == low:
            return b
    # soft: unique prefix / containment
    hits = [b for b in allowed if low in _norm(b) or _norm(b) in low]
    if len(hits) == 1:
        return hits[0]
    return None


def resolve_brand_via_llm(
    text: str,
    *,
    db_path: Optional[Path] = None,
    use_cache: bool = True,
) -> Optional[str]:
    """Map buyer misspelling to one allowed brand via DeepSeek, or None if unsure.

    Skips the call when aliases already match (caller should check). Caches by hint.
    Tries cheap phonetic alias match before calling the LLM.
    """
    hint = residual_brand_hint(text or "")
    if not hint:
        return None
    cache_key = _norm(hint)
    if use_cache and cache_key in _llm_brand_cache:
        return _llm_brand_cache[cache_key]

    allowed = allowed_brands(db_path=db_path)
    if not allowed:
        if use_cache:
            _llm_brand_cache[cache_key] = None
        return None

    # Cheap path: phonetic/fuzzy alias or exact allow-list match
    cheap = _cheap_alias_brand(hint) or _match_allowed_brand(hint, allowed)
    if cheap:
        if use_cache:
            _llm_brand_cache[cache_key] = cheap
        return cheap

    from . import llm

    allow_csv = ", ".join(allowed)
    messages = [
        {
            "role": "system",
            "content": (
                "You map mistyped/phonetic tire brand names "
                "(often Russian spelling of Latin brands) to exactly one name "
                "from the allowed list. Prefer the closest phonetic match over null "
                "when the hint is clearly a brand attempt. "
                'Reply JSON only: {"brand":"Name"} or {"brand":null}. '
                "Examples: ecogama/екогама/йокогама -> Yokohama; "
                "пирели -> Pirelli; бридж -> Bridgestone; asdfgh -> null."
            ),
        },
        {
            "role": "user",
            "content": (
                f"allowed: {allow_csv}\n"
                f"buyer: {(text or '').strip()[:180]}\n"
                f"hint: {hint}"
            ),
        },
    ]
    mapped: Optional[str] = None
    try:
        raw = llm.chat_completion(messages, temperature=0.0)
    except Exception:
        mapped = None
    else:
        mapped = _parse_llm_brand_json(raw, allowed)

    if use_cache:
        _llm_brand_cache[cache_key] = mapped
    return mapped


def _parse_llm_brand_json(raw: str, allowed: list[str]) -> Optional[str]:
    s = (raw or "").strip()
    if not s:
        return None
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, count=1, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s, count=1)
    data = None
    try:
        data = json.loads(s)
    except json.JSONDecodeError:
        m = re.search(r"\{[^{}]*\}", s, flags=re.DOTALL)
        if m:
            try:
                data = json.loads(m.group(0))
            except json.JSONDecodeError:
                data = None
    if not isinstance(data, dict):
        return None
    brand_val = data.get("brand")
    if brand_val is None:
        return None
    return _match_allowed_brand(str(brand_val), allowed)


def clear_llm_brand_cache() -> None:
    _llm_brand_cache.clear()


def parse_brand(text: str, *, db_path: Optional[Path] = None) -> tuple[str, str]:
    """Return (canonical_brand_for_sql, display_name)."""
    hit = _brand_alias_hit(text or "")
    if hit:
        return hit
    low = _norm(text or "")
    brands = known_brands() if db_path is None else _load_db_brands(db_path)
    best = ""
    for b in brands:
        bn = _norm(b)
        if len(bn) < 3:
            continue
        if re.search(rf"(?<!\w){re.escape(bn)}(?!\w)", low):
            if len(bn) > len(_norm(best)):
                best = b
    if best:
        return best, best
    return "", ""


def parse_tire_query(text: str, *, db_path: Optional[Path] = None) -> TireQuery:
    brand, brand_disp = parse_brand(text, db_path=db_path)
    width, profile, diameter = parse_full_size(text)
    if not diameter:
        diameter = parse_diameter(text)
    season_key, season_label = parse_season(text)
    return TireQuery(
        brand=brand,
        brand_display=brand_disp or brand,
        width=width,
        profile=profile,
        diameter=diameter,
        season_key=season_key,
        season_label=season_label,
    )


def merge_tire_queries(*parts: TireQuery) -> TireQuery:
    """Later non-empty fields overwrite earlier (history → current).

    Brand change resets prior season/size so a new brand query does not inherit
    «лето» from an earlier Pirelli turn, etc.
    """
    out = TireQuery()
    for q in parts:
        if not q:
            continue
        brand_changed = bool(
            q.brand
            and out.brand
            and _norm(q.brand) != _norm(out.brand)
        )
        if brand_changed:
            out = TireQuery()
        if q.brand:
            out.brand = q.brand
            out.brand_display = q.brand_display or q.brand
        if q.width:
            out.width = q.width
        if q.profile:
            out.profile = q.profile
        if q.diameter:
            out.diameter = q.diameter
        if q.season_key:
            out.season_key = q.season_key
            out.season_label = q.season_label
    return out


def _parse_history_user_query(
    content: str, *, db_path: Optional[Path] = None
) -> TireQuery:
    """Parse a prior user turn; recover LLM/cheap brand for misspellings (екогама)."""
    q = parse_tire_query(content, db_path=db_path)
    if q.brand:
        return q
    if not looks_like_unknown_brand_size_query(content, db_path=db_path):
        return q
    mapped = resolve_brand_via_llm(content, db_path=db_path)
    if mapped:
        q.brand = mapped
        q.brand_display = mapped
    return q


def _parse_clarify_assist_query(
    content: str, *, db_path: Optional[Path] = None
) -> TireQuery:
    """Brand/size from bot clarify («Yokohama 225/65 R17 — лето или зима?»).

    Season is cleared: «лето или зима» must not count as winter/summer.
    """
    q = parse_tire_query(content, db_path=db_path)
    q.season_key = ""
    q.season_label = ""
    return q


def collect_tire_query(
    message: str,
    history: Optional[list] = None,
    *,
    db_path: Optional[Path] = None,
    brand_override: str = "",
) -> TireQuery:
    """Merge brand/size/season from recent turns + current message.

    User turns contribute params (with brand LLM recovery for misspellings).
    Assistant clarify turns contribute brand/size only so a season-only reply
    («лето») still searches after «екогама 225 65 17» → Yokohama clarify.
    """
    parts: list[TireQuery] = []
    if history:
        for turn in history:
            if not isinstance(turn, dict):
                continue
            role = (turn.get("role") or "user").strip().lower()
            content = str(turn.get("content") or "")
            if not content.strip():
                continue
            if role == "user":
                parts.append(_parse_history_user_query(content, db_path=db_path))
            elif role == "assistant" and _CLARIFY_ASSIST_RE.search(content):
                parts.append(_parse_clarify_assist_query(content, db_path=db_path))
    cur = parse_tire_query(message, db_path=db_path)
    if brand_override and not cur.brand:
        cur.brand = brand_override
        cur.brand_display = brand_override
    elif (
        not cur.brand
        and looks_like_unknown_brand_size_query(message, db_path=db_path)
    ):
        mapped = resolve_brand_via_llm(message, db_path=db_path)
        if mapped:
            cur.brand = mapped
            cur.brand_display = mapped
    parts.append(cur)
    return merge_tire_queries(*parts)


def looks_like_brand_size_query(q: TireQuery) -> bool:
    """Brand + diameter/full size without needing an article."""
    if not q.brand:
        return False
    return bool(q.diameter or q.has_full_size)


def is_season_refine_message(text: str, *, db_path: Optional[Path] = None) -> bool:
    """True when the message mainly refines season (шипы/лето/зима), not a new brand+size."""
    q = parse_tire_query(text or "", db_path=db_path)
    if not q.season_key:
        return False
    # Full brand+size(+season) is a normal search, not a refine follow-up
    if q.brand and (q.has_full_size or q.diameter):
        return False
    return True


def history_awaiting_tire_clarify(history: Optional[list]) -> bool:
    if not history:
        return False
    for turn in reversed(history):
        if not isinstance(turn, dict):
            continue
        role = (turn.get("role") or "").strip().lower()
        content = str(turn.get("content") or "")
        if role == "assistant" and _CLARIFY_ASSIST_RE.search(content):
            return True
        if role == "user" and content.strip():
            return False
    return False


def _season_short(season: str) -> str:
    s = (season or "").strip().lower()
    if "шип" in s and "нешип" not in s:
        return "шипы"
    if "нешип" in s or "липуч" in s:
        return "липучка"
    if s.startswith("зим"):
        return "зима"
    if s.startswith("лет"):
        return "лето"
    return season.strip() if season else ""


def clarify_reply(q: TireQuery) -> str:
    brand = q.brand_display or q.brand or ""
    size_hint = ""
    if q.has_full_size:
        size_hint = f"{q.width}/{q.profile} R{q.diameter}"
    elif q.diameter:
        size_hint = f"R{q.diameter}"

    need_season = not q.season_key
    need_size = not q.has_full_size

    if brand and size_hint and need_season and need_size:
        return (
            f"{brand} {size_hint} — лето или зима? "
            f"Полный размер (например 195/65 R{q.diameter or '15'})?"
        )
    if brand and size_hint and need_season and not need_size:
        return f"{brand} {size_hint} — лето или зима?"
    if brand and need_size and not need_season:
        season = q.season_label or "сезон"
        return (
            f"{brand}, {season} — уточните полный размер "
            f"(например 195/65 R{q.diameter or '15'})."
        )
    if brand and need_season and need_size:
        return (
            f"{brand} — лето или зима? "
            "И полный размер (например 195/65 R15)."
        )
    return (
        "Уточните, пожалуйста: лето или зима? "
        "И полный размер (например 195/65 R15)."
    )


def _season_sql_filter(season_key: str) -> tuple[str, tuple]:
    if season_key == "summer":
        return "season = ?", ("Летние",)
    if season_key == "stud":
        return "season = ?", ("Зимние шипованные",)
    if season_key == "friction":
        return "season = ?", ("Зимние нешипованные",)
    if season_key == "winter":
        return "season LIKE ?", ("Зимние%",)
    return "", ()


def search_listings(
    q: TireQuery,
    *,
    db_path: Optional[Path] = None,
    limit: int = _SEARCH_CAP,
) -> TireSearchResult:
    """Search in_feed listings by brand + full size + season."""
    result = TireSearchResult(query=q)
    if not q.brand or not q.has_full_size:
        result.error = "недостаточно параметров для поиска"
        return result

    path = db_path or stock_lookup.resolve_db_path()
    if not path:
        result.error = "база остатков не найдена"
        return result
    try:
        conn = stock_lookup._open_ro(path)
    except (OSError, sqlite3.Error) as exc:
        result.error = f"ошибка открытия БД: {exc}"
        return result

    try:
        where = [
            "in_feed = 1",
            "LOWER(brand) = LOWER(?)",
            "width = ?",
            "profile = ?",
            "diameter = ?",
        ]
        args: list = [q.brand, q.width, q.profile, q.diameter]
        season_sql, season_args = _season_sql_filter(q.season_key)
        if season_sql:
            where.append(season_sql)
            args.extend(season_args)

        sql = (
            "SELECT article_id, brand, model, width, profile, diameter, season, "
            "title, in_feed FROM listings WHERE "
            + " AND ".join(where)
            + " ORDER BY article_id LIMIT ?"
        )
        args.append(int(limit))
        rows = conn.execute(sql, args).fetchall()

        seen: set[str] = set()
        hits: list[ListingHit] = []
        for row in rows:
            art = str(row["article_id"] or "").strip()
            if not art or art in seen:
                continue
            seen.add(art)
            hits.append(
                ListingHit(
                    article=art,
                    brand=str(row["brand"] or ""),
                    model=str(row["model"] or ""),
                    width=str(row["width"] or ""),
                    profile=str(row["profile"] or ""),
                    diameter=str(row["diameter"] or ""),
                    season=str(row["season"] or ""),
                    title=str(row["title"] or ""),
                    in_feed=bool(row["in_feed"]),
                )
            )
        result.hits = hits
    except sqlite3.Error as exc:
        result.error = str(exc)
    finally:
        conn.close()
    return result


def format_hits_reply(hits: list[ListingHit], q: TireQuery) -> tuple[str, bool, str]:
    """Return (reply, escalate, reason) for search hits."""
    brand = q.brand_display or q.brand
    size = f"{q.width}/{q.profile} R{q.diameter}"
    season = q.season_label or ""

    if not hits:
        params = " ".join(x for x in (brand, size, season) if x)
        if q.season_key == "stud":
            return (
                f"Шипов {brand} {size} в выкладке сейчас не вижу. "
                "Могу показать лето/липучку по этому размеру — напишите, или передам менеджеру.",
                True,
                f"поиск brand+size: 0 шипов ({params})",
            )
        return (
            f"По параметрам ({params}) в выкладке сейчас не вижу. "
            "Передам менеджеру — уточнит наличие.",
            True,
            f"поиск brand+size: 0 совпадений ({params})",
        )

    if len(hits) == 1:
        h = hits[0]
        fact = stock_lookup.build_stock_fact(h.article)
        if fact.found:
            if fact.status == "под заказ 1-2 дня":
                return (
                    f"{h.title or brand} (арт. {h.article}) — под заказ, срок 1–2 дня.",
                    False,
                    f"единственное совпадение арт. {h.article}, под заказ",
                )
            if fact.status == "в наличии на складе":
                addr = ""
                if fact.addresses:
                    addr = " Самовывоз: " + "; ".join(fact.addresses) + "."
                return (
                    f"{h.title or brand} (арт. {h.article}) — в наличии.{addr}",
                    False,
                    f"единственное совпадение арт. {h.article}, в наличии",
                )
            if fact.status == "нет в продаже":
                return (
                    f"{h.title or brand} (арт. {h.article}) — сейчас не в выкладке.",
                    False,
                    f"единственное совпадение арт. {h.article}, нет в продаже",
                )
        return (
            f"Нашёл {h.title or brand}, арт. {h.article}. "
            "Напишите этот артикул — проверю наличие точнее.",
            False,
            f"единственное совпадение арт. {h.article}, статус неясен",
        )

    show = hits[:_LIST_LIMIT]
    lines = [f"В выкладке {brand} {size} — несколько вариантов ({len(hits)}):"]
    for h in show:
        title = h.title or f"{h.brand} {h.width}/{h.profile} R{h.diameter}"
        seas = _season_short(h.season)
        extra = f", {seas}" if seas else ""
        lines.append(f"• {title}{extra} — арт. {h.article}")
    if len(hits) > _LIST_LIMIT:
        lines.append(
            f"И ещё {len(hits) - _LIST_LIMIT} — напишите артикул нужного, проверю наличие."
        )
        return (
            "\n".join(lines),
            True,
            f"много совпадений brand+size: {len(hits)}",
        )
    lines.append("Напишите артикул — скажу наличие точнее.")
    return (
        "\n".join(lines),
        False,
        f"несколько совпадений brand+size: {len(hits)}",
    )


def params_context(q: TireQuery) -> str:
    parts = []
    if q.brand_display or q.brand:
        parts.append(q.brand_display or q.brand)
    if q.has_full_size:
        parts.append(f"{q.width}/{q.profile} R{q.diameter}")
    elif q.diameter:
        parts.append(f"R{q.diameter}")
    if q.season_label:
        parts.append(q.season_label)
    return " ".join(parts)
