"""Live stock snapshot for Avito chat sandbox (SQLite + ERP УШК register)."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import erp_register

ROOT = Path(__file__).resolve().parent

_ARTICLE_PREFIX_RE = re.compile(r"\b(?:md|pg)_(\d{4,7})\b", re.IGNORECASE)
# Explicit markers win over bare leading digits (Avito ad id often comes first).
# Matches: арт. 13790 | [арт. 13790] | артикул: 13790 | article=13790
_ARTICLE_LABELED_RE = re.compile(
    r"(?:\[\s*)?(?:артикул|article|арт\.?)\s*[:=.]?\s*(?:md_|pg_)?(\d{4,7})\b",
    re.IGNORECASE,
)
_ARTICLE_EQ_RE = re.compile(
    r"(?:listing_id|id)\s*[=:]\s*(?:md_|pg_)?(\d{4,7})\b",
    re.IGNORECASE,
)
_BARE_ARTICLE_RE = re.compile(r"(?<!\d)(\d{4,7})(?!\d)")
_AVAIL_Q_RE = re.compile(
    r"(налич|прода[её]т|ещ[её]\s*прод|под\s*заказ|остал|есть\s*ли|"
    r"в\s*наличии|актуальн|снял[ио]?|прода[её]те|"
    # bare «есть» / «имеется» (e.g. «пирелли на 15 есть»)
    r"(?<!\w)есть(?!\w)|(?<!\w)имеется(?!\w))",
    re.IGNORECASE,
)
_PRICE_Q_RE = re.compile(
    r"(цен[аыуе]|стоимост|по\s*чём|почем|скупк|"
    r"сколько\s+(?:\S+\s+){0,3}стоит|"
    r"сколько\s+(?:\S+\s+){0,3}цен)",
    re.IGNORECASE,
)
_YEAR_Q_RE = re.compile(
    r"(год\s*выпуск|какого\s+(?:\S+\s+){0,2}года|DOT|недел[яи].*год|"
    r"свеж(ие|ая|ий)|датинг)",
    re.IGNORECASE,
)
_ORDER_HINT_RE = re.compile(r"под\s*заказ", re.IGNORECASE)
_STOCK_HINT_RE = re.compile(r"в\s*наличии", re.IGNORECASE)


@dataclass(frozen=True)
class StockFact:
    article: str
    in_posting: bool
    status: str  # в наличии на складе / под заказ 1-2 дня / нет в продаже / неизвестно
    addresses: tuple[str, ...]
    title: str
    price: Optional[float]
    card_text: str
    found: bool
    lookup_error: str = ""


def candidate_db_paths() -> list[Path]:
    env = (os.environ.get("AVITO_STOCK_DB") or "").strip()
    out: list[Path] = []
    if env:
        out.append(Path(env))
    out.extend(
        [
            Path("/opt/avito_tires_parser/data/avito_stock.db"),
            ROOT.parent / "avito_stock_migrate" / "data" / "avito_stock.db",
            ROOT.parent / "data" / "avito_stock.db",
            Path("/opt/avito_tires_parser") / "data" / "avito_stock.db",
        ]
    )
    seen: set[str] = set()
    uniq: list[Path] = []
    for p in out:
        key = str(p)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(p)
    return uniq


def resolve_db_path() -> Optional[Path]:
    for p in candidate_db_paths():
        try:
            if p.is_file():
                return p
        except OSError:
            continue
    return None


def is_availability_question(text: str) -> bool:
    return bool(_AVAIL_Q_RE.search(text or ""))


def is_price_question(text: str) -> bool:
    return bool(_PRICE_Q_RE.search(text or ""))


def is_year_question(text: str) -> bool:
    return bool(_YEAR_Q_RE.search(text or ""))


def history_has_price_question(history: Optional[list]) -> bool:
    """True if a recent user turn asked about price (for bare-article follow-ups)."""
    if not history:
        return False
    for turn in reversed(history):
        if not isinstance(turn, dict):
            continue
        role = (turn.get("role") or "user").strip().lower()
        if role != "user":
            continue
        content = str(turn.get("content") or "")
        if is_price_question(content):
            return True
        # Stop at last substantive user question that isn't only digits/article
        if content.strip() and not re.fullmatch(
            r"(?:md_|pg_)?\d{4,7}", content.strip(), flags=re.I
        ):
            return False
    return False


def history_has_year_question(history: Optional[list]) -> bool:
    if not history:
        return False
    for turn in reversed(history):
        if not isinstance(turn, dict):
            continue
        role = (turn.get("role") or "user").strip().lower()
        if role != "user":
            continue
        content = str(turn.get("content") or "")
        if is_year_question(content):
            return True
        if content.strip() and not re.fullmatch(
            r"(?:md_|pg_)?\d{4,7}", content.strip(), flags=re.I
        ):
            return False
    return False


def history_sticky_article(history: Optional[list]) -> Optional[str]:
    """Recover article from dialog history for follow-ups (price/year/avail).

    Preference:
    1) buyer turns — labeled «арт. N» / message digits (same as extract_article)
    2) assistant turns — labeled «арт. N» only (avoids bare prices like 6990 ₽)
    """
    if not history:
        return None
    for turn in reversed(history):
        if not isinstance(turn, dict):
            continue
        role = (turn.get("role") or "user").strip().lower()
        if role != "user":
            continue
        content = str(turn.get("content") or "")
        got = extract_article(content, prefer_message=True)
        if got:
            return got
    for turn in reversed(history):
        if not isinstance(turn, dict):
            continue
        role = (turn.get("role") or "").strip().lower()
        if role not in ("assistant", "bot"):
            continue
        content = str(turn.get("content") or "")
        labeled = _articles_in_text(content, labeled_only=True)
        if labeled:
            return labeled[0]
    return None


def extract_article(
    message: str = "",
    listing_context: Optional[str] = None,
    *,
    article: Optional[str] = None,
    prefer_message: bool = False,
) -> Optional[str]:
    """Resolve article: labeled in message first, then bare / sticky / listing.

    Message candidates win over a stale sticky when prefer_message=True or when
    the message itself is a bare article / contains «арт. …» / «артикул …».
    """
    cands = extract_article_candidates(
        message,
        listing_context,
        article=article,
        prefer_message=prefer_message,
    )
    return cands[0] if cands else None


def extract_article_candidates(
    message: str = "",
    listing_context: Optional[str] = None,
    *,
    article: Optional[str] = None,
    prefer_message: bool = False,
) -> list[str]:
    """Ordered unique article candidates (labeled → bare → sticky → listing)."""
    msg = message or ""
    msg_labeled = _articles_in_text(msg, labeled_only=True)
    msg_all = _articles_in_text(msg, labeled_only=False)
    sticky = (
        _normalize_article(str(article))
        if article is not None and str(article).strip()
        else None
    )

    msg_is_bare = bool(
        re.fullmatch(r"(?:md_|pg_)?\d{4,7}", msg.strip(), flags=re.I)
    )
    msg_has_label = bool(msg_labeled)
    use_message = bool(msg_all) and (prefer_message or msg_is_bare or msg_has_label)

    ordered: list[str] = []

    def _add(tok: Optional[str]) -> None:
        if not tok:
            return
        if tok not in ordered:
            ordered.append(tok)

    if use_message:
        # Labeled markers first (арт. N), then other message digits (ad id, etc.)
        for tok in msg_labeled:
            _add(tok)
        for tok in msg_all:
            _add(tok)

    if sticky:
        _add(sticky)

    ctx = (listing_context or "").strip()
    if ctx:
        if ctx.startswith("{") and ctx.endswith("}"):
            try:
                obj = json.loads(ctx)
                if isinstance(obj, dict):
                    for key in ("article", "артикул", "article_id", "listing_id", "id"):
                        if obj.get(key) is not None and str(obj.get(key)).strip():
                            _add(_normalize_article(str(obj.get(key))))
            except json.JSONDecodeError:
                pass
        for tok in _articles_in_text(ctx, labeled_only=False):
            _add(tok)

    if not use_message:
        for tok in msg_all:
            _add(tok)

    return ordered


def _normalize_article(raw: str) -> Optional[str]:
    s = (raw or "").strip()
    if not s:
        return None
    m = _ARTICLE_PREFIX_RE.search(s)
    if m:
        return m.group(1)
    m = re.fullmatch(r"(?:md_|pg_)?(\d{4,7})", s, flags=re.IGNORECASE)
    if m:
        return m.group(1)
    m = _ARTICLE_LABELED_RE.search(s)
    if m:
        return m.group(1)
    m = _ARTICLE_EQ_RE.search(s)
    if m:
        return m.group(1)
    digits = _BARE_ARTICLE_RE.search(s)
    if digits:
        return digits.group(1)
    return None


def _looks_like_price_context(text: str, start: int, end: int) -> bool:
    """True if digit span sits in a price phrase (₽ / руб / «цена …»)."""
    window = text[max(0, start - 24) : min(len(text), end + 16)]
    if re.search(r"₽|руб\.?|\bр\.\b", window, flags=re.IGNORECASE):
        return True
    before = text[max(0, start - 24) : start]
    if re.search(r"цен[аыуе]?\s*[:=]?\s*$", before, flags=re.IGNORECASE):
        return True
    if re.search(r"(ориентир\w*|стоимост\w*)\s*$", before, flags=re.IGNORECASE):
        return True
    return False


def _articles_in_text(text: str, *, labeled_only: bool) -> list[str]:
    """Collect article tokens from text; labeled/prefixed before bare digits."""
    if not text:
        return []
    out: list[str] = []
    seen: set[str] = set()

    def _push(tok: Optional[str]) -> None:
        if not tok or tok in seen:
            return
        seen.add(tok)
        out.append(tok)

    for m in _ARTICLE_PREFIX_RE.finditer(text):
        _push(m.group(1))
    for m in _ARTICLE_LABELED_RE.finditer(text):
        _push(m.group(1))
    for m in _ARTICLE_EQ_RE.finditer(text):
        _push(m.group(1))
    if labeled_only:
        return out
    for m in _BARE_ARTICLE_RE.finditer(text):
        if _looks_like_price_context(text, m.start(1), m.end(1)):
            continue
        _push(m.group(1))
    return out


def _first_article_in_text(text: str, *, prefer_prefixed: bool = True) -> Optional[str]:
    cands = _articles_in_text(text, labeled_only=False)
    if not cands:
        return None
    if prefer_prefixed:
        return cands[0]
    # Rare: skip prefix preference — still return first bare-or-any
    return cands[0]


def _open_ro(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _parse_ad_availability(html_or_title: str) -> Optional[str]:
    """Read only the listing headline — informational, not source of addresses."""
    text = html_or_title or ""
    if not text:
        return None
    m = re.search(r"<strong[^>]*>(.*?)</strong>", text, flags=re.IGNORECASE | re.DOTALL)
    head = m.group(1) if m else text[:180]
    head = re.sub(r"<[^>]+>", " ", head)
    head = re.sub(r"\s+", " ", head).strip()
    if _ORDER_HINT_RE.search(head):
        return "под заказ 1-2 дня"
    if _STOCK_HINT_RE.search(head) or re.search(r"шины\s+в\s*наличии", head, re.I):
        return "в наличии на складе"
    return None


def _fmt_price(value: Optional[float]) -> str:
    if value is None:
        return "—"
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "—"
    if n <= 0:
        return "—"
    if abs(n - round(n)) < 0.01:
        return f"{int(round(n))} ₽"
    return f"{n:.2f} ₽"


def build_stock_fact(
    article: str,
    *,
    db_path: Optional[Path] = None,
    include_price: bool = False,
    include_year: bool = False,
) -> StockFact:
    art = _normalize_article(article) or str(article or "").strip()
    path = db_path or resolve_db_path()
    if not path:
        return StockFact(
            article=art or "?",
            in_posting=False,
            status="неизвестно",
            addresses=(),
            title="",
            price=None,
            found=False,
            lookup_error="база остатков не найдена",
            card_text=(
                f"Артикул {art or '?'}\n"
                "Снимок склада: недоступен (файл БД не найден).\n"
                "Не выдумывать наличие — спросить артикул или эскалировать."
            ),
        )
    if not art:
        return StockFact(
            article="?",
            in_posting=False,
            status="неизвестно",
            addresses=(),
            title="",
            price=None,
            found=False,
            lookup_error="артикул не указан",
            card_text=(
                "Артикул неизвестен.\n"
                "Снимок склада: нет данных.\n"
                "Не выдумывать наличие — попросить артикул или эскалировать."
            ),
        )

    try:
        conn = _open_ro(path)
    except sqlite3.Error as exc:
        return StockFact(
            article=art,
            in_posting=False,
            status="неизвестно",
            addresses=(),
            title="",
            price=None,
            found=False,
            lookup_error=f"ошибка открытия БД: {exc}",
            card_text=(
                f"Артикул {art}\n"
                f"Снимок склада: ошибка чтения ({exc}).\n"
                "Не выдумывать наличие — эскалировать."
            ),
        )

    try:
        resolved = _resolve_article_in_db(conn, art)
        art = resolved or art

        posting = conn.execute(
            "SELECT article, nomenclature, quantity, ushk_in_stock, recommended_price, "
            "avito_price_fixed FROM posting_items WHERE article = ?",
            (art,),
        ).fetchone()
        stock = conn.execute(
            "SELECT article, name, quantity, ushk_in_stock, price, avito_price "
            "FROM stock_items WHERE article = ?",
            (art,),
        ).fetchone()
        listings = conn.execute(
            "SELECT listing_id, article_id, store_key, address, title, price, "
            "description_html, in_feed FROM listings "
            "WHERE article_id = ? OR listing_id IN (?, ?, ?) "
            "ORDER BY in_feed DESC, listing_id",
            (art, art, f"md_{art}", f"pg_{art}"),
        ).fetchall()
        if not listings:
            aid_row = conn.execute(
                "SELECT avito_id FROM avito_ids WHERE article = ?",
                (art,),
            ).fetchone()
            if aid_row and aid_row["avito_id"]:
                listings = conn.execute(
                    "SELECT listing_id, article_id, store_key, address, title, price, "
                    "description_html, in_feed FROM listings WHERE avito_id = ?",
                    (str(aid_row["avito_id"]),),
                ).fetchall()
    except sqlite3.Error as exc:
        return StockFact(
            article=art,
            in_posting=False,
            status="неизвестно",
            addresses=(),
            title="",
            price=None,
            found=False,
            lookup_error=str(exc),
            card_text=(
                f"Артикул {art}\n"
                f"Снимок склада: ошибка запроса ({exc}).\n"
                "Не выдумывать наличие — эскалировать."
            ),
        )
    finally:
        conn.close()

    in_posting = posting is not None
    found = bool(posting or stock or listings)

    # ERP register: source of truth for warehouse presence / addresses
    ushk_lines, erp_error = erp_register.fetch_ushk_lines(art)
    erp_ok = not erp_error
    erp_has_ushk = bool(ushk_lines)

    snapshot_ushk = False
    if posting is not None:
        snapshot_ushk = bool(posting["ushk_in_stock"])
    elif stock is not None:
        snapshot_ushk = bool(stock["ushk_in_stock"])

    ad_hint: Optional[str] = None
    for row in listings:
        ad_hint = _parse_ad_availability(str(row["description_html"] or ""))
        if ad_hint:
            break
        ad_hint = _parse_ad_availability(str(row["title"] or ""))
        if ad_hint:
            break

    notes: list[str] = []
    addresses: list[str] = []
    bring_hints: list[str] = []

    if in_posting:
        if erp_ok:
            if erp_has_ushk:
                status = "в наличии на складе"
                addresses = _addresses_from_ushk(ushk_lines)
                bring_hints = _bring_hints_from_ushk(ushk_lines)
            else:
                status = "под заказ 1-2 дня"
                addresses = []
        else:
            # Fallback: snapshot flag only — never invent store from listings
            if snapshot_ushk:
                status = "в наличии на складе"
            else:
                status = "под заказ 1-2 дня"
            addresses = []
            notes.append(
                "Адреса из реестра ERP недоступны — не угадывать точку "
                f"({erp_error})."
            )
    elif found:
        status = "нет в продаже"
        addresses = []
    else:
        status = "неизвестно"
        addresses = []

    title = ""
    if posting is not None:
        title = str(posting["nomenclature"] or "").strip()
    if not title and stock is not None:
        title = str(stock["name"] or "").strip()
    if not title and listings:
        title = str(listings[0]["title"] or "").strip()

    price: Optional[float] = None
    if posting is not None:
        fixed = posting["avito_price_fixed"]
        rec = posting["recommended_price"]
        if fixed is not None and float(fixed) > 0:
            price = float(fixed)
        elif rec is not None and float(rec) > 0:
            price = float(rec)
    if price is None and listings:
        for row in listings:
            if row["price"] is not None and float(row["price"]) > 0:
                price = float(row["price"])
                break
    if price is None and stock is not None:
        ap = stock["avito_price"]
        if ap is not None and float(ap) > 0:
            price = float(ap)

    selling = "да" if in_posting else "нет"
    if not found:
        selling = "нет данных"

    addr_parts: list[str] = []
    if addresses:
        addr_parts.append("самовывоз: " + "; ".join(addresses))
    if bring_hints:
        addr_parts.extend(bring_hints)
    if status == "в наличии на складе":
        addr_line = "; ".join(addr_parts) if addr_parts else (
            "—" if erp_ok else "недоступны (ERP)"
        )
    elif status == "под заказ 1-2 дня":
        # Do not suggest «менеджер уточнит где забрать» — address unknown until arrival.
        addr_line = "—"
    else:
        addr_line = "—"

    lines = [
        f"Артикул {art}",
        f"В выкладке Avito: {selling}",
        f"Статус: {status if found else 'артикул не найден в снимке склада'}",
        f"Адреса / выдача (по реестру ERP / УШК): {addr_line}",
        f"Название: {title or '—'}",
    ]
    if include_price:
        lines.append(f"Цена: {_fmt_price(price)}")
        lines.append(
            "Покупатель спросил про цену — можно назвать точную сумму выше "
            "(без слова «ориентировочная»). Не предлагай скидку."
        )
    else:
        lines.append(
            "Цену в ответе НЕ называть (она в объявлении Avito; озвучивание провоцирует торг)."
        )

    if include_year:
        if status == "под заказ 1-2 дня":
            lines.append(
                "Покупатель спросил про год — ответить: посмотрим только после прихода; "
                "все шины, которые продаём, максимально свежие. Конкретный год сейчас не называть."
            )
        elif status == "в наличии на складе":
            lines.append(
                "Покупатель спросил про год — шины на наших складах: можем посмотреть/уточнить "
                "на точке. Конкретный год из головы не выдумывать."
            )
        elif found:
            lines.append(
                "Покупатель спросил про год — конкретной даты нет; не выдумывать; "
                "можно предложить уточнить у менеджера / попросить артикул при сомнении."
            )
    else:
        lines.append(
            "Год выпуска / DOT / «свежие» в ответе НЕ упоминать "
            "(только если покупатель сам спросил)."
        )

    if erp_ok and ushk_lines:
        lines.append("УШК по реестру ERP:")
        for ul in ushk_lines:
            qty_s = erp_register.fmt_qty(ul.quantity)
            if ul.mode == erp_register.MODE_BRING_NEXT_WORKDAY:
                hint = ul.reply_hint or erp_register.DEFAULT_BLAGOVAR_REPLY
                lines.append(f"  • {ul.supplier}: {qty_s} шт → {hint}")
            elif ul.address:
                lines.append(f"  • {ul.supplier}: {qty_s} шт → самовывоз: {ul.address}")
            else:
                lines.append(f"  • {ul.supplier}: {qty_s} шт → самовывоз (уточнить адрес у менеджера)")
    elif erp_ok and in_posting and not ushk_lines:
        lines.append("УШК по реестру ERP: нет строк с qty>0 — под заказ.")
    elif not erp_ok:
        lines.append(
            f"Реестр ERP: недоступен — статус по снимку ushk_in_stock={int(snapshot_ushk)}."
        )

    for note in notes:
        lines.append(note)

    if ad_hint and ad_hint != status:
        lines.append(f"В тексте объявления указано: {ad_hint} (адрес объявления не использовать)")
    if not found:
        lines.append("Не выдумывать наличие — попросить уточнить артикул или эскалировать.")
    elif status == "под заказ 1-2 дня":
        lines.append(
            "Важно: это под заказ (1–2 дня). В ответе на «есть в наличии?» — коротко: "
            "«Под заказ, срок 1–2 дня.» Не утверждать что лежит на складе, не называть "
            "адрес из объявления, не писать «после привоза менеджер уточнит где забрать», "
            "не упоминать год/цену без вопроса."
        )
    elif status == "в наличии на складе" and (addresses or bring_hints):
        lines.append(
            "Называть только точки/формулировки из списка УШК выше. "
            "Благоварская (и mode bring_next_workday) — НЕ адрес самовывоза, "
            "а «колёса на складе, привезём на следующий рабочий день»."
        )
    elif status == "в наличии на складе":
        lines.append(
            "В наличии по ERP, но без понятной точки выдачи — не угадывать адрес, уточнит менеджер."
        )
    elif status == "нет в продаже":
        lines.append("Сейчас не в выкладке Avito — сказать что снято / нет в продаже.")

    return StockFact(
        article=art,
        in_posting=in_posting,
        status=status if found else "неизвестно",
        addresses=tuple(addresses),
        title=title,
        price=price,
        found=found,
        lookup_error=erp_error if (in_posting and not erp_ok) else "",
        card_text="\n".join(lines),
    )


def _addresses_from_ushk(lines: list[erp_register.UshkLine]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for ul in lines:
        if ul.mode != erp_register.MODE_PICKUP:
            continue
        addr = (ul.address or "").strip()
        if not addr or addr in seen:
            continue
        seen.add(addr)
        out.append(addr)
    return out


def _bring_hints_from_ushk(lines: list[erp_register.UshkLine]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for ul in lines:
        if ul.mode != erp_register.MODE_BRING_NEXT_WORKDAY:
            continue
        hint = (ul.reply_hint or erp_register.DEFAULT_BLAGOVAR_REPLY).strip()
        if not hint or hint in seen:
            continue
        seen.add(hint)
        out.append(hint)
    return out


def _resolve_article_in_db(conn: sqlite3.Connection, token: str) -> Optional[str]:
    """If token is listing_id / avito_id / md_N — return bare article."""
    t = (token or "").strip()
    if not t:
        return None
    m = re.fullmatch(r"(?:md|pg)_(\d{4,7})", t, flags=re.IGNORECASE)
    if m:
        return m.group(1)
    if re.fullmatch(r"\d{4,7}", t):
        return t
    row = conn.execute(
        "SELECT article_id FROM listings WHERE listing_id = ? OR avito_id = ? LIMIT 1",
        (t, t),
    ).fetchone()
    if row and row["article_id"]:
        return str(row["article_id"]).strip()
    row = conn.execute(
        "SELECT article FROM avito_ids WHERE avito_id = ? LIMIT 1",
        (t,),
    ).fetchone()
    if row and row["article"]:
        return str(row["article"]).strip()
    return t if t.isdigit() else None


def stock_fact_card(
    message: str = "",
    listing_context: Optional[str] = None,
    *,
    article: Optional[str] = None,
    db_path: Optional[Path] = None,
    include_price: Optional[bool] = None,
    include_year: Optional[bool] = None,
    prefer_message: bool = True,
) -> Optional[StockFact]:
    """Build fact card if article can be resolved; else None.

    Tries candidates in preference order (labeled арт. → bare → sticky).
    If an early candidate is missing from the snapshot but a later one hits — use the hit.
    """
    cands = extract_article_candidates(
        message,
        listing_context,
        article=article,
        prefer_message=prefer_message,
    )
    if not cands:
        return None
    want_price = (
        include_price
        if include_price is not None
        else is_price_question(message or "")
    )
    want_year = (
        include_year
        if include_year is not None
        else is_year_question(message or "")
    )
    first: Optional[StockFact] = None
    for art in cands:
        fact = build_stock_fact(
            art,
            db_path=db_path,
            include_price=want_price,
            include_year=want_year,
        )
        if first is None:
            first = fact
        if fact.found:
            return fact
    return first
