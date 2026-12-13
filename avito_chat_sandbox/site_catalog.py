# -*- coding: utf-8 -*-
"""Site catalog provider contract (shinaufa.ru Postgres) — channel=site.

This module is a **read-only contract + stubs** for a future shinaufa.ru chatbot.
It mirrors the fact fields BotCore already expects from the Avito channel
(``stock_lookup.StockFact`` / ``tire_query.ListingHit``), but talks to the
**site** catalog (Postgres ``products`` + town offer tables), not Avito SQLite/ERP.

How the bot would select a provider later (not wired into ``bot.py`` yet)::

    channel = os.environ.get("CHAT_CATALOG_CHANNEL", "avito")  # "avito" | "site"
    if channel == "site":
        # town MUST come from the site widget (session/cookie/geo city picker)
        fact = site_catalog.lookup_article(code, town=town)
        hits = site_catalog.search_brand_size(q, town=town)
    else:
        fact = stock_lookup.build_stock_fact(article)
        hits = tire_query.search_listings(q)

---------------------------------------------------------------------------
Product decisions (encoded below)
---------------------------------------------------------------------------

**Price**
- Default ``price_field="retail"`` for first-contact bot replies (guest pricelist).
- Other columns stay reachable via ``price_field``: ``vip`` | ``small`` | ``wholesale``
  (and any future B2B mapping from site ``pricelist_id``). Do **not** hardcode
  retail-only forever — param + ``PRICE_FIELDS`` are the extension point.

**Town (required context for the site widget)**
- Client's **city selection on the site** drives which offers table is queried:
  ``ufa`` → table ``ufa``; ``sterlitamak`` → table ``sterlitamak``
  (see ``OFFERS_TABLE_BY_TOWN`` / ``controllers/towns.php``).
- Widget / chat embed **must** pass ``town`` from site session, cookie, or geo
  city switcher — do not invent the city from the chat text alone.
- Stub helpers still default ``town=ufa`` for offline smoke; live site channel
  should treat missing town as a widget bug.

**Availability (critical)**
- **Pickup points (owned shops)** for the selected town → «в наличии»
  (``SHOPS_BY_TOWN[town]`` qty from ``availability`` jsonb).
- **Central warehouse (id 54 / ЦС)** + **external suppliers / delivery** →
  «под заказ», **never** as pickup «в наличии».
- ``include_central=True``: include CS qty in the **order** path (labeled ЦС);
  it still does **not** count toward pickup stock / ``qty`` / shop addresses.
- ``include_central=False`` (default retail): ignore key ``54`` in availability
  (site retail visitor does not treat ЦС as a shop).

**Lead time**
- Under-order replies use real ``offers.days`` from the **selected town** row
  (ufa vs sterlitamak). Do **not** hardcode «1–2 дня» for the site channel.

**Assortment**
- Default answers: **passenger / light-truck tires** — model ``type`` in
  ``CAR_TYPE_IDS`` ``("2","3")``.
- Moto / truck / agri / quad remain **queryable** when the client asks —
  pass ``product_types`` (or expand via ``category``).
- **Disks / wheels** are first-class in the contract: ``category`` =
  ``tires`` | ``wheels`` | ``auto``, plus ``search_wheels`` / lookup with a
  type filter mirrored from PHP ``controllers/wheels.php`` + ``products`` tree.
  Default channel answers stay **tires-first**.

**Read-only**
- SELECT only; DSN from env ``SHINAUFA_PG_DSN`` (never hardcode passwords).

Season codes on model ``m.params`` (site) vs Avito listing labels::

    site: season S|W, studs present → шипы; winter without studs key → friction
    bot season_key: summer|winter|stud|friction  (same as tire_query)

PHP sources mirrored:
- ``controllers/tyres.php`` search_page / item joins
- ``controllers/wheels.php`` disk search / type filters / products params
- ``controllers/products.php`` article tree by ``code``
- ``controllers/towns.php`` OFFERS_TABLE + shop ids + city switcher
- ``controllers/index.php`` PRICE_FIELD by pricelist_id
- ``controllers/suppliers.php`` availability → location / days

Ambiguity (check on deploy): exact cookie/session key for selected town on
shinaufa.ru (often set by ``Towns`` / city switcher) — widget must read the
same source the site storefront uses for ``OFFERS_TABLE``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Mapping, Optional, Protocol, Sequence, runtime_checkable

# ---------------------------------------------------------------------------
# Town / shops (from Towns::init)
# Pickup «в наличии» = SHOPS only. ЦС (54) is order-path, never a pickup shop.
# ---------------------------------------------------------------------------

TOWN_UFA = "ufa"
TOWN_STERLITAMAK = "sterlitamak"
DEFAULT_TOWN = TOWN_UFA  # offline stub default only; widget must pass real town

# offers table name == town key (towns.php OFFERS_TABLE)
OFFERS_TABLE_BY_TOWN: Mapping[str, str] = {
    TOWN_UFA: "ufa",
    TOWN_STERLITAMAK: "sterlitamak",
}

TOWN_ID_BY_TOWN: Mapping[str, int] = {
    TOWN_UFA: 1,
    TOWN_STERLITAMAK: 12,
}

# Shop supplier_id → address label (availability jsonb keys) — pickup points
SHOPS_BY_TOWN: Mapping[str, Mapping[int, str]] = {
    TOWN_UFA: {
        42: "ул. Бакалинская 31",
        45: "ул. Интернациональная 115/1",
        57: "ул. Майкопская 18",
        83: "пр. Мебельщиков 8А",
        100: "ул. Менделеева 21",
        46: "ул. Пугачёва 15/1",
        13: "ул. Уфимское шоссе 34",
    },
    TOWN_STERLITAMAK: {
        99: "ул. Водолаженко 214",
        87: "ул. Раевский тракт 4",
    },
}

WAREHOUSE_CENTRAL_ID = 54  # «Центральный склад» / ЦС — always «под заказ», never pickup
WAREHOUSE_CENTRAL_LABEL = "Центральный склад"

# Price columns on ufa/sterlitamak (Index::$user->pricelist_id)
PRICE_FIELDS = ("retail", "vip", "small", "wholesale")
DEFAULT_PRICE_FIELD = "retail"  # first-contact bot; others via price_field=

# Catalog category for search / lookup
CATEGORIES = ("tires", "wheels", "auto")
DEFAULT_CATEGORY = "tires"  # tires-first default channel

# Tire model ``m.params->>'type'`` (tyres.php). Default = passenger + light truck (C).
CAR_TYPE_IDS: tuple[str, ...] = ("2", "3")
MOTO_TYPE_IDS: tuple[str, ...] = ("1",)
TRUCK_AGRI_TYPE_IDS: tuple[str, ...] = ("4", "5", "6")  # truck / agri — confirm vs PHP
QUAD_TYPE_IDS: tuple[str, ...] = ("7",)
DEFAULT_PRODUCT_TYPES: tuple[str, ...] = CAR_TYPE_IDS

# Wheels tree root on products (wheels.php) — confirm against live PHP if differs
WHEELS_BRAND_PARENT_ID = 2  # tires brands typically under parent_id=1

# DSN placeholder — never commit real credentials
# Example: postgresql://shinaufa:***@127.0.0.1:5432/shinaufa
ENV_DSN = "SHINAUFA_PG_DSN"
ENV_CHANNEL = "CHAT_CATALOG_CHANNEL"  # "avito" | "site"

_ARTICLE_RE = re.compile(r"^(?:md_|pg_)?(\d{4,10})$", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Fact / hit dataclasses (bot-facing; parallel to StockFact / ListingHit)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WarehouseQty:
    """One shop / ЦС / supplier line derived from availability jsonb.

    ``source``:
      shop     — owned pickup point for selected town («в наличии»)
      central  — ЦС id 54 («под заказ»; never pickup)
      supplier — external delivery («под заказ»)
    ``owned`` is True only for pickup shops (compat with older card formatters).
    """

    supplier_id: int
    label: str  # address or supplier / ЦС name
    qty: int
    owned: bool = False  # True only for SHOPS pickup points
    source: str = "supplier"  # shop | central | supplier


@dataclass(frozen=True)
class SiteStockCard:
    """Fact card for channel=site — same job as ``stock_lookup.StockFact``.

    Fields the bot / LLM card_text should expose:
    article, title, price, qty (pickup shops), warehouses, season,
    under_order, days (from town offers row), town.

    Status mapping:
      qty (shops) > 0                         → «в наличии на складе»
      qty==0 and (qty_delivery|qty_central|days>0) → «под заказ» (+ days)
      else                                    → «нет в продаже» / not found
    """

    article: str
    found: bool
    status: str  # в наличии на складе / под заказ / нет в продаже / неизвестно
    title: str
    brand: str = ""
    model: str = ""
    price: Optional[float] = None
    price_field: str = DEFAULT_PRICE_FIELD
    qty: int = 0  # owned **shops** sum only (pickup «в наличии»)
    qty_central: int = 0  # ЦС (54) when include_central — order path
    qty_delivery: int = 0  # external suppliers — order path
    days: Optional[int] = None  # offers.days for selected town (lead time under order)
    under_order: bool = False
    warehouses: tuple[WarehouseQty, ...] = ()
    addresses: tuple[str, ...] = ()  # owned shop labels with qty>0
    season_code: str = ""  # S / W / ""
    season_label: str = ""  # лето / зима (шип) / …
    studs: Optional[bool] = None  # True/False/None
    width: Optional[float] = None
    profile: Optional[float] = None
    diameter: Optional[float] = None
    town: str = DEFAULT_TOWN
    category: str = DEFAULT_CATEGORY  # tires | wheels | auto
    product_id: Optional[int] = None
    card_text: str = ""
    lookup_error: str = ""
    channel: str = "site"


@dataclass
class SiteListingHit:
    """One SKU from brand+size (or wheels) search — parallel to ``tire_query.ListingHit``."""

    article: str
    brand: str
    model: str
    width: str
    profile: str
    diameter: str
    season: str  # human label (tires); empty for wheels unless needed
    title: str
    price: Optional[float] = None
    qty: int = 0  # pickup shops
    under_order: bool = False
    days: Optional[int] = None  # offers.days for town
    status: str = ""
    town: str = DEFAULT_TOWN
    category: str = DEFAULT_CATEGORY


@dataclass
class SiteSearchResult:
    hits: list[SiteListingHit] = field(default_factory=list)
    town: str = DEFAULT_TOWN
    price_field: str = DEFAULT_PRICE_FIELD
    category: str = DEFAULT_CATEGORY
    product_types: tuple[str, ...] = DEFAULT_PRODUCT_TYPES
    error: str = ""
    channel: str = "site"


@runtime_checkable
class CatalogProvider(Protocol):
    """Minimal provider surface BotCore can swap by channel."""

    channel: str

    def lookup_article(
        self,
        article: str,
        *,
        town: str = DEFAULT_TOWN,
        price_field: str = DEFAULT_PRICE_FIELD,
        include_central: bool = False,
        category: str = DEFAULT_CATEGORY,
    ) -> SiteStockCard: ...

    def search_brand_size(
        self,
        *,
        brand: str,
        width: float | int | str,
        profile: float | int | str,
        diameter: float | int | str,
        season_key: str = "",
        town: str = DEFAULT_TOWN,
        price_field: str = DEFAULT_PRICE_FIELD,
        product_types: Sequence[str] | None = None,
        category: str = DEFAULT_CATEGORY,
        limit: int = 25,
        max_days: int = 100,
        include_central: bool = False,
    ) -> SiteSearchResult: ...

    def search_wheels(
        self,
        *,
        brand: str = "",
        width: float | int | str = "",
        diameter: float | int | str = "",
        pcd: str = "",
        et: float | int | str = "",
        dia: float | int | str = "",
        town: str = DEFAULT_TOWN,
        price_field: str = DEFAULT_PRICE_FIELD,
        limit: int = 25,
        max_days: int = 100,
        include_central: bool = False,
    ) -> SiteSearchResult: ...


# ---------------------------------------------------------------------------
# SQL sketches (read-only; mirrored from PHP — do not execute from stubs)
# ---------------------------------------------------------------------------

# products.php — article by code (SKU leaf), walk brand←model←sku
SQL_LOOKUP_ARTICLE = """
-- town offers table: ufa | sterlitamak  (MUST match widget town)
-- :price_field is a trusted identifier from PRICE_FIELDS, not user input
-- offers.days = lead time for under-order in that town (do not hardcode)
WITH RECURSIVE tree AS (
    SELECT 1 AS depth, id, parent_id, name, code, params
    FROM products
    WHERE active AND code = :code
    UNION ALL
    SELECT tree.depth + 1, products.id, products.parent_id,
           products.name, products.code, products.params
    FROM products
    JOIN tree ON products.id = tree.parent_id
)
SELECT tree.*,
       offers.availability,
       offers.quantity,
       offers.days,
       offers.{price_field} AS price,
       offers.old, offers.attract, offers.margin
FROM tree
LEFT JOIN {offers_table} offers ON tree.id = offers.product_id
ORDER BY depth
"""

# tyres.php search_page — brand + size jsonb containment + season on model
# Default product_types IN ('2','3'); expand via :product_types when client asks
SQL_SEARCH_BRAND_SIZE = """
SELECT offers.availability,
       offers.quantity,
       offers.days,
       offers.{price_field} AS price,
       p.id, p.name, p.code, p.params,
       m.params->>'season' AS season,
       m.params->>'studs' AS studs,
       m.params->>'type' AS type_id,
       m.name AS model,
       b.name AS brand
FROM {offers_table} offers
JOIN products p ON offers.product_id = p.id
JOIN products m ON p.parent_id = m.id
JOIN products b ON m.parent_id = b.id
WHERE b.parent_id = 1
  AND b.active AND m.active
  AND b.name ILIKE :brand          -- or exact match after alias normalize
  AND :pjson <@ p.params           -- {"width":225,"profile":65,"diameter":17}
  AND :mjson <@ m.params           -- {"season":"S"} or {"season":"W","studs":1}
  AND m.params->>'type' = ANY(:product_types)  -- default ('2','3'); moto/truck/…
  AND offers.days <= :max_days
ORDER BY
  -- owned **shops** first (pickup «в наличии»); ЦС/suppliers sort later
  CASE
    WHEN (
      COALESCE((offers.availability->>'42')::int,0)
    + COALESCE((offers.availability->>'45')::int,0)
    + COALESCE((offers.availability->>'57')::int,0)
    + COALESCE((offers.availability->>'83')::int,0)
    + COALESCE((offers.availability->>'100')::int,0)
    + COALESCE((offers.availability->>'46')::int,0)
    + COALESCE((offers.availability->>'13')::int,0)
    ) > 0 THEN 1
    ELSE 3
  END,
  offers.{price_field},
  p.name
LIMIT :limit
"""

# Example: Yokohama 225/65 R17 summer (site), town=ufa, retail — like /tyres/summer/…
SQL_EXAMPLE_YOKOHAMA_225_65_R17_SUMMER = """
SELECT offers.availability,
       offers.quantity,
       offers.days,
       offers.retail AS price,
       p.code, p.name,
       m.name AS model,
       b.name AS brand,
       m.params->>'season' AS season
FROM ufa offers
JOIN products p ON offers.product_id = p.id
JOIN products m ON p.parent_id = m.id
JOIN products b ON m.parent_id = b.id
WHERE b.parent_id = 1
  AND b.active AND m.active
  AND b.name ILIKE 'Yokohama'
  AND '{"width": 225, "profile": 65, "diameter": 17}'::jsonb <@ p.params
  AND '{"season": "S"}'::jsonb <@ m.params
  AND m.params->>'type' IN ('2', '3')
  AND offers.days <= 100
ORDER BY offers.retail, p.name
LIMIT 25
"""

# wheels.php — lighter stub; params shape follows site disk SKU (confirm in PHP)
# Typical keys: width, diameter, pcd, et (offset), dia (hub). Brand tree parent_id=2.
SQL_SEARCH_WHEELS = """
SELECT offers.availability,
       offers.quantity,
       offers.days,
       offers.{price_field} AS price,
       p.id, p.name, p.code, p.params,
       m.name AS model,
       b.name AS brand
FROM {offers_table} offers
JOIN products p ON offers.product_id = p.id
JOIN products m ON p.parent_id = m.id
JOIN products b ON m.parent_id = b.id
WHERE b.parent_id = {wheels_brand_parent_id}  -- WHEELS_BRAND_PARENT_ID
  AND b.active AND m.active
  AND (:brand = '' OR b.name ILIKE :brand)
  AND :pjson <@ p.params
  -- :pjson built from width/diameter/pcd/et/dia filters (omit empty keys)
  AND offers.days <= :max_days
ORDER BY offers.{price_field}, p.name
LIMIT :limit
"""


# ---------------------------------------------------------------------------
# Helpers (pure; usable by a future live implementation)
# ---------------------------------------------------------------------------


def normalize_article(raw: str) -> Optional[str]:
    s = (raw or "").strip()
    if not s:
        return None
    m = _ARTICLE_RE.fullmatch(s)
    return m.group(1) if m else (s if s.isdigit() else None)


def normalize_town(town: str) -> str:
    """Map widget / site city → town key (offers table).

    Empty → DEFAULT_TOWN for stubs only; live widget should always send a city.
    """
    t = (town or DEFAULT_TOWN).strip().lower()
    if t in ("стр", "sterlitamak", "sterlytamak", "стерлитамак"):
        return TOWN_STERLITAMAK
    return TOWN_UFA if t in ("", "ufa", "уфа") else t


def offers_table(town: str) -> str:
    t = normalize_town(town)
    if t not in OFFERS_TABLE_BY_TOWN:
        raise ValueError(f"unknown town: {town!r} (want ufa|sterlitamak)")
    return OFFERS_TABLE_BY_TOWN[t]


def resolve_price_field(price_field: str = DEFAULT_PRICE_FIELD) -> str:
    """Default retail; vip/small/wholesale remain valid for B2B / future logic."""
    pf = (price_field or DEFAULT_PRICE_FIELD).strip().lower()
    if pf not in PRICE_FIELDS:
        raise ValueError(f"price_field must be one of {PRICE_FIELDS}, got {price_field!r}")
    return pf


def resolve_category(category: str = DEFAULT_CATEGORY) -> str:
    c = (category or DEFAULT_CATEGORY).strip().lower()
    if c in ("disk", "disks", "disc", "discs", "wheel", "диск", "диски"):
        return "wheels"
    if c in ("tyre", "tyres", "tire", "шина", "шины"):
        return "tires"
    if c not in CATEGORIES:
        raise ValueError(f"category must be one of {CATEGORIES}, got {category!r}")
    return c


def resolve_product_types(
    product_types: Sequence[str] | None = None,
    *,
    category: str = DEFAULT_CATEGORY,
) -> tuple[str, ...]:
    """Default passenger tires (2,3); pass explicit ids when client asks moto/truck/…"""
    cat = resolve_category(category)
    if cat == "wheels":
        return ()  # wheels filter by params, not tire type ids
    if product_types is None:
        return DEFAULT_PRODUCT_TYPES if cat in ("tires", "auto") else ()
    out = tuple(str(x).strip() for x in product_types if str(x).strip())
    return out or DEFAULT_PRODUCT_TYPES


def season_to_model_json(season_key: str) -> tuple[dict, Optional[str]]:
    """Map bot season_key → (mjson containment, extra WHERE fragment or None).

    Returns (mjson, extra_sql) where extra_sql may be
    ``NOT jsonb_exists(m.params, 'studs')`` for friction (PHP tyres.php).
    """
    key = (season_key or "").strip().lower()
    if key == "summer":
        return {"season": "S"}, None
    if key == "stud":
        return {"season": "W", "studs": 1}, None
    if key == "friction":
        return {"season": "W"}, "NOT jsonb_exists(m.params, 'studs')"
    if key == "winter":
        return {"season": "W"}, None
    return {}, None


def season_label_from_row(season_code: str, studs: Optional[bool]) -> str:
    code = (season_code or "").strip().upper()
    if code == "S":
        return "лето"
    if code == "W":
        if studs is True:
            return "зима (шип)"
        if studs is False:
            return "зима (нешип)"
        return "зима"
    return ""


def size_params_json(
    width: float | int | str,
    profile: float | int | str,
    diameter: float | int | str,
) -> dict:
    """SKU ``p.params`` containment object (numeric, as PHP float-cast)."""

    def _num(v: float | int | str) -> float:
        return float(str(v).strip().upper().replace(",", "."))

    return {"width": _num(width), "profile": _num(profile), "diameter": _num(diameter)}


def wheels_params_json(
    *,
    width: float | int | str = "",
    diameter: float | int | str = "",
    pcd: str = "",
    et: float | int | str = "",
    dia: float | int | str = "",
) -> dict:
    """Disk SKU ``p.params`` containment — keys aligned with wheels.php / products.

    Empty filters are omitted. Confirm exact key names against live PHP
    (width / diameter / pcd / et / dia are the usual set).
    """

    def _num(v: float | int | str) -> float:
        return float(str(v).strip().upper().replace(",", "."))

    out: dict = {}
    if str(width).strip():
        out["width"] = _num(width)
    if str(diameter).strip():
        out["diameter"] = _num(diameter)
    if str(pcd).strip():
        out["pcd"] = str(pcd).strip()
    if str(et).strip():
        out["et"] = _num(et)
    if str(dia).strip():
        out["dia"] = _num(dia)
    return out


def parse_availability(
    availability_json: object,
    *,
    town: str = DEFAULT_TOWN,
    include_central: bool = False,
) -> tuple[int, int, int, tuple[WarehouseQty, ...], tuple[str, ...]]:
    """Split availability jsonb into pickup shops vs order path (ЦС + suppliers).

    Returns (qty_shops, qty_central, qty_delivery, lines, owned_addresses).

    - Shops for ``town`` → «в наличии» (owned / pickup).
    - ЦС (54): always order path, never pickup. Matches PHP retail
      (``WAREHOUSES`` empty → ЦС falls into delivery). ``include_central=True``
      labels it as «Центральный склад» / ``qty_central``; ``False`` counts it in
      ``qty_delivery`` (same under-order outcome).
    - Other supplier ids → delivery / «под заказ».
    """
    shops = dict(SHOPS_BY_TOWN.get(normalize_town(town), {}))
    shop_ids = set(shops)

    raw: Mapping[str, object]
    if isinstance(availability_json, str):
        import json

        raw = json.loads(availability_json or "{}")
    elif isinstance(availability_json, dict):
        raw = availability_json
    else:
        raw = {}

    lines: list[WarehouseQty] = []
    qty_shops = 0
    qty_central = 0
    qty_delivery = 0
    addresses: list[str] = []

    for key, val in raw.items():
        try:
            sid = int(key)
            q = int(val or 0)
        except (TypeError, ValueError):
            continue
        if q <= 0:
            continue
        if sid in shop_ids:
            label = shops.get(sid) or str(sid)
            lines.append(
                WarehouseQty(sid, label, q, owned=True, source="shop")
            )
            qty_shops += q
            addresses.append(label)
        elif sid == WAREHOUSE_CENTRAL_ID:
            if include_central:
                lines.append(
                    WarehouseQty(
                        sid,
                        WAREHOUSE_CENTRAL_LABEL,
                        q,
                        owned=False,
                        source="central",
                    )
                )
                qty_central += q
            else:
                # PHP retail: ЦС not a shop → delivery / под заказ
                lines.append(
                    WarehouseQty(
                        sid,
                        WAREHOUSE_CENTRAL_LABEL,
                        q,
                        owned=False,
                        source="supplier",
                    )
                )
                qty_delivery += q
        else:
            lines.append(
                WarehouseQty(sid, f"поставщик {sid}", q, owned=False, source="supplier")
            )
            qty_delivery += q

    lines.sort(key=lambda x: ({"shop": 0, "central": 1, "supplier": 2}.get(x.source, 9), x.label))
    return qty_shops, qty_central, qty_delivery, tuple(lines), tuple(addresses)


def status_from_qty(
    qty_owned: int,
    qty_delivery: int,
    *,
    qty_central: int = 0,
    days: Optional[int] = None,
    found: bool = True,
) -> tuple[str, bool]:
    """Return (status, under_order).

    Pickup shops → в наличии. ЦС + suppliers + positive ``offers.days`` → под заказ.
    """
    if not found:
        return "неизвестно", False
    if qty_owned > 0:
        return "в наличии на складе", False
    if qty_delivery > 0 or qty_central > 0 or (days is not None and days > 0):
        return "под заказ", True
    return "нет в продаже", False


def format_site_card(card: SiteStockCard, *, include_price: bool = True) -> str:
    """Build LLM fact block (site channel wording — not Avito/ERP)."""
    lines = [
        f"Канал: сайт shinaufa.ru ({card.town})",
        f"Категория: {card.category}",
        f"Артикул {card.article}",
        f"Статус: {card.status if card.found else 'артикул не найден в каталоге сайта'}",
        f"Название: {card.title or '—'}",
    ]
    if card.brand or card.model:
        lines.append(f"Бренд / модель: {card.brand} {card.model}".strip())
    if card.season_label or card.season_code:
        lines.append(f"Сезон: {card.season_label or card.season_code}")
    if card.addresses:
        lines.append("Самовывоз (магазины города): " + "; ".join(card.addresses))
    elif card.status == "в наличии на складе":
        lines.append("Самовывоз: в наличии по городу (адрес уточнить)")
    elif card.under_order:
        # Use real offers.days for this town — never invent «1–2 дня»
        if card.days is not None:
            lines.append(
                f"Под заказ, срок {card.days} дн. (по данным сайта для {card.town}). "
                "Адрес самовывоза до прихода не называть."
            )
        else:
            lines.append(
                "Под заказ (срок уточнить по городу). "
                "Адрес самовывоза до прихода не называть."
            )
    else:
        lines.append("Адреса: —")
    lines.append(f"Кол-во в магазинах города (наличие): {card.qty}")
    if card.qty_central:
        lines.append(f"Центральный склад (под заказ, не самовывоз): {card.qty_central}")
    if card.qty_delivery:
        lines.append(f"У поставщиков (под заказ): {card.qty_delivery}")
    if include_price:
        if card.price is not None and card.price > 0:
            p = int(card.price) if abs(card.price - round(card.price)) < 0.01 else card.price
            lines.append(f"Цена ({card.price_field}): {p} ₽")
        else:
            lines.append(f"Цена ({card.price_field}): —")
    else:
        lines.append("Цену в ответе НЕ называть, пока покупатель не спросил.")
    if card.warehouses:
        lines.append("Наличие по точкам:")
        for w in card.warehouses:
            if w.source == "shop":
                kind = "магазин"
            elif w.source == "central":
                kind = "ЦС (заказ)"
            else:
                kind = "поставщик"
            lines.append(f"  • [{kind}] {w.label}: {w.qty} шт")
    if card.lookup_error:
        lines.append(f"Ошибка: {card.lookup_error}")
    if not card.found:
        lines.append("Не выдумывать наличие — попросить артикул или эскалировать.")
    elif card.under_order:
        lines.append(
            "Важно: под заказ (ЦС/поставщики ≠ наличие в магазине). "
            "Не утверждать, что лежит в точке самовывоза; не называть чужие адреса. "
            "Срок брать из days карточки, не из шаблона «1–2 дня»."
        )
    return "\n".join(lines)


def dsn_from_env() -> Optional[str]:
    """Postgres DSN from env; None if unset.

    Prefer ``SHINAUFA_PG_DSN``. Else assemble from discrete
    ``SHINAUFA_PG_HOST`` / ``_PORT`` / ``_DB`` / ``_USER`` / ``_PASSWORD``.
    """
    direct = (os.environ.get(ENV_DSN) or "").strip()
    if direct:
        return direct
    host = (os.environ.get("SHINAUFA_PG_HOST") or "").strip()
    user = (os.environ.get("SHINAUFA_PG_USER") or "").strip()
    password = os.environ.get("SHINAUFA_PG_PASSWORD")
    if not host or not user or password is None:
        return None
    from urllib.parse import quote_plus

    port = (os.environ.get("SHINAUFA_PG_PORT") or "5432").strip() or "5432"
    db = (os.environ.get("SHINAUFA_PG_DB") or os.environ.get("SHINAUFA_PG_DATABASE") or "shinaufa").strip()
    return (
        f"postgresql://{quote_plus(user)}:{quote_plus(password)}"
        f"@{host}:{port}/{quote_plus(db)}"
    )


def selected_channel() -> str:
    """``avito`` (default) or ``site`` — how BotCore would branch later."""
    raw = (os.environ.get(ENV_CHANNEL) or "avito").strip().lower()
    return "site" if raw == "site" else "avito"


def _shop_qty_sql(town: str, column: str = "offers.availability") -> str:
    shops = SHOPS_BY_TOWN.get(normalize_town(town), {})
    if not shops:
        return "0"
    parts = [f"COALESCE(({column}->>'{sid}')::int,0)" for sid in shops]
    return "(" + "+".join(parts) + ")"


def _connect(dsn: str):
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("psycopg2 required for site catalog") from exc
    conn = psycopg2.connect(dsn, connect_timeout=8)
    conn.set_session(readonly=True, autocommit=True)
    return conn, RealDictCursor


def _studs_bool(raw: object) -> Optional[bool]:
    if raw is None or raw == "":
        return None
    try:
        return int(raw) == 1
    except (TypeError, ValueError):
        s = str(raw).strip().lower()
        if s in ("1", "true", "yes", "да"):
            return True
        if s in ("0", "false", "no", "нет"):
            return False
        return None


def _price_float(raw: object) -> Optional[float]:
    if raw is None:
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _days_int(raw: object) -> Optional[int]:
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _params_dict(raw: object) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        import json

        try:
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _hit_from_row(
    row: Mapping[str, object],
    *,
    town: str,
    include_central: bool,
) -> SiteListingHit:
    avail = row.get("availability")
    qty_shops, qty_central, qty_delivery, _lines, _addr = parse_availability(
        avail, town=town, include_central=include_central
    )
    days = _days_int(row.get("days"))
    status, under = status_from_qty(
        qty_shops, qty_delivery, qty_central=qty_central, days=days, found=True
    )
    params = _params_dict(row.get("params"))
    season_code = str(row.get("season") or "").strip().upper()
    studs = _studs_bool(row.get("studs"))
    season_label = season_label_from_row(season_code, studs)
    code = str(row.get("code") or "").strip()
    brand = str(row.get("brand") or "").strip()
    model = str(row.get("model") or "").strip()
    title = str(row.get("name") or "").strip() or f"{brand} {model}".strip()
    return SiteListingHit(
        article=code,
        brand=brand,
        model=model,
        width=str(params.get("width") or ""),
        profile=str(params.get("profile") or ""),
        diameter=str(params.get("diameter") or ""),
        season=season_label or season_code,
        title=title,
        price=_price_float(row.get("price")),
        qty=qty_shops,
        under_order=under,
        days=days,
        status=status,
        town=town,
        category="tires",
    )


def format_site_hits_reply(
    hits: Sequence[SiteListingHit],
    *,
    brand: str = "",
    width: object = "",
    profile: object = "",
    diameter: object = "",
    season_label: str = "",
    town: str = DEFAULT_TOWN,
) -> tuple[str, bool, str]:
    """Site-channel brand+size reply (prices from site retail)."""
    size = f"{width}/{profile} R{diameter}"
    head = " ".join(x for x in (brand, size, season_label) if x)
    town_n = normalize_town(town)
    town_ru = "Стерлитамак" if town_n == TOWN_STERLITAMAK else "Уфа"

    if not hits:
        return (
            f"По параметрам ({head}) в каталоге сайта ({town_ru}) сейчас не вижу. "
            "Передам менеджеру — уточнит наличие.",
            True,
            f"site search: 0 ({head}, {town_n})",
        )

    if len(hits) == 1:
        h = hits[0]
        price_s = ""
        if h.price is not None:
            p = int(h.price) if abs(h.price - round(h.price)) < 0.01 else h.price
            price_s = f" Цена: {p} ₽."
        if h.status == "в наличии на складе":
            return (
                f"{h.title or brand} (арт. {h.article}) — в наличии на сайте ({town_ru}).{price_s}",
                False,
                f"site единственное совпадение арт. {h.article}, в наличии",
            )
        if h.under_order:
            days_s = f", срок {h.days} дн." if h.days is not None else ""
            return (
                f"{h.title or brand} (арт. {h.article}) — под заказ{days_s}.{price_s}",
                False,
                f"site единственное совпадение арт. {h.article}, под заказ",
            )
        return (
            f"{h.title or brand} (арт. {h.article}) — сейчас нет в продаже на сайте.{price_s}",
            False,
            f"site единственное совпадение арт. {h.article}, нет",
        )

    list_limit = 5
    show = list(hits)[:list_limit]
    lines = [
        f"На сайте ({town_ru}) {brand} {size} — несколько вариантов ({len(hits)}):"
    ]
    for h in show:
        title = h.title or f"{h.brand} {h.width}/{h.profile} R{h.diameter}"
        seas = f", {h.season}" if h.season else ""
        if h.price is not None:
            p = int(h.price) if abs(h.price - round(h.price)) < 0.01 else h.price
            price_bit = f", {p} ₽"
        else:
            price_bit = ""
        if h.status == "в наличии на складе":
            st = "в наличии"
        elif h.under_order:
            st = f"под заказ {h.days} дн." if h.days is not None else "под заказ"
        else:
            st = h.status or "—"
        lines.append(f"• {title}{seas}{price_bit} — арт. {h.article} ({st})")
    if len(hits) > list_limit:
        lines.append(
            f"И ещё {len(hits) - list_limit} — напишите артикул нужного, проверю наличие."
        )
        return "\n".join(lines), True, f"site много совпадений: {len(hits)}"
    lines.append("Напишите артикул — скажу наличие точнее.")
    return "\n".join(lines), False, f"site несколько совпадений: {len(hits)}"


# ---------------------------------------------------------------------------
# Live provider (read-only Postgres)
# ---------------------------------------------------------------------------


class SiteCatalogProvider:
    """Live read-only provider against shinaufa.ru Postgres catalog."""

    channel = "site"

    def __init__(self, dsn: Optional[str] = None) -> None:
        self.dsn = dsn if dsn is not None else dsn_from_env()

    def lookup_article(
        self,
        article: str,
        *,
        town: str = DEFAULT_TOWN,
        price_field: str = DEFAULT_PRICE_FIELD,
        include_central: bool = False,
        category: str = DEFAULT_CATEGORY,
    ) -> SiteStockCard:
        art = normalize_article(article) or str(article or "").strip()
        town_n = normalize_town(town)
        pf = resolve_price_field(price_field)
        cat = resolve_category(category)
        if not art:
            return _with_card_text(
                SiteStockCard(
                    article="?",
                    found=False,
                    status="неизвестно",
                    title="",
                    town=town_n,
                    price_field=pf,
                    category=cat,
                    lookup_error="артикул не указан",
                )
            )
        if not self.dsn:
            return _with_card_text(
                SiteStockCard(
                    article=art,
                    found=False,
                    status="неизвестно",
                    title="",
                    town=town_n,
                    price_field=pf,
                    category=cat,
                    lookup_error=f"{ENV_DSN} не задан",
                )
            )
        table = offers_table(town_n)
        sql = f"""
WITH RECURSIVE tree AS (
    SELECT 1 AS depth, id, parent_id, name, code, params
    FROM products
    WHERE active AND code = %(code)s
    UNION ALL
    SELECT tree.depth + 1, products.id, products.parent_id,
           products.name, products.code, products.params
    FROM products
    JOIN tree ON products.id = tree.parent_id
)
SELECT tree.depth, tree.id, tree.parent_id, tree.name, tree.code, tree.params,
       offers.availability, offers.quantity, offers.days,
       offers.{pf} AS price
FROM tree
LEFT JOIN {table} offers ON tree.id = offers.product_id
ORDER BY depth
"""
        try:
            conn, cursor_factory = _connect(self.dsn)
            try:
                with conn.cursor(cursor_factory=cursor_factory) as cur:
                    # code is integer on site; fall back to text if needed
                    try:
                        code_val: object = int(art)
                    except ValueError:
                        code_val = art
                    cur.execute(sql, {"code": code_val})
                    rows = cur.fetchall()
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 — surface as lookup_error
            return _with_card_text(
                SiteStockCard(
                    article=art,
                    found=False,
                    status="неизвестно",
                    title="",
                    town=town_n,
                    price_field=pf,
                    category=cat,
                    lookup_error=f"ошибка Postgres: {exc}",
                )
            )

        if not rows:
            return _with_card_text(
                SiteStockCard(
                    article=art,
                    found=False,
                    status="неизвестно",
                    title="",
                    town=town_n,
                    price_field=pf,
                    category=cat,
                    lookup_error="артикул не найден в каталоге сайта",
                )
            )

        sku = rows[0]
        model_row = rows[1] if len(rows) > 1 else None
        brand_row = rows[2] if len(rows) > 2 else None
        brand = str((brand_row or {}).get("name") or "").strip()
        model = str((model_row or {}).get("name") or "").strip()
        title = str(sku.get("name") or "").strip()
        mparams = _params_dict((model_row or {}).get("params"))
        pparams = _params_dict(sku.get("params"))
        season_code = str(mparams.get("season") or "").strip().upper()
        studs = _studs_bool(mparams.get("studs"))
        qty_shops, qty_central, qty_delivery, lines, addresses = parse_availability(
            sku.get("availability"), town=town_n, include_central=include_central
        )
        days = _days_int(sku.get("days"))
        # If join missed offers on sku (rare), still found as product
        has_offer = sku.get("availability") is not None or sku.get("price") is not None
        status, under = status_from_qty(
            qty_shops,
            qty_delivery,
            qty_central=qty_central,
            days=days,
            found=True,
        )
        if not has_offer and qty_shops == 0 and qty_delivery == 0 and qty_central == 0:
            status, under = "нет в продаже", False

        def _num(key: str) -> Optional[float]:
            v = pparams.get(key)
            if v is None:
                return None
            try:
                return float(v)
            except (TypeError, ValueError):
                return None

        card = SiteStockCard(
            article=str(sku.get("code") or art),
            found=True,
            status=status,
            title=title,
            brand=brand,
            model=model,
            price=_price_float(sku.get("price")),
            price_field=pf,
            qty=qty_shops,
            qty_central=qty_central,
            qty_delivery=qty_delivery,
            days=days,
            under_order=under,
            warehouses=lines,
            addresses=addresses,
            season_code=season_code,
            season_label=season_label_from_row(season_code, studs),
            studs=studs,
            width=_num("width"),
            profile=_num("profile"),
            diameter=_num("diameter"),
            town=town_n,
            category=cat,
            product_id=int(sku["id"]) if sku.get("id") is not None else None,
        )
        return _with_card_text(card)

    def search_brand_size(
        self,
        *,
        brand: str,
        width: float | int | str,
        profile: float | int | str,
        diameter: float | int | str,
        season_key: str = "",
        town: str = DEFAULT_TOWN,
        price_field: str = DEFAULT_PRICE_FIELD,
        product_types: Sequence[str] | None = None,
        category: str = DEFAULT_CATEGORY,
        limit: int = 25,
        max_days: int = 100,
        include_central: bool = False,
    ) -> SiteSearchResult:
        import json

        town_n = normalize_town(town)
        pf = resolve_price_field(price_field)
        cat = resolve_category(category)
        types = resolve_product_types(product_types, category=cat)
        result = SiteSearchResult(
            town=town_n,
            price_field=pf,
            category=cat,
            product_types=types,
        )
        if cat == "wheels":
            result.error = "для дисков используйте search_wheels"
            return result
        if not (brand and str(width) and str(profile) and str(diameter)):
            result.error = "недостаточно параметров для поиска"
            return result
        if not self.dsn:
            result.error = f"{ENV_DSN} не задан"
            return result

        table = offers_table(town_n)
        pjson = size_params_json(width, profile, diameter)
        mjson, friction_extra = season_to_model_json(season_key)
        shop_expr = _shop_qty_sql(town_n)
        season_extra = f" AND {friction_extra}" if friction_extra else ""
        mjson_clause = " AND %(mjson)s::jsonb <@ m.params" if mjson else ""
        types_list = list(types) if types else list(DEFAULT_PRODUCT_TYPES)

        sql = f"""
SELECT offers.availability,
       offers.quantity,
       offers.days,
       offers.{pf} AS price,
       p.id, p.name, p.code, p.params,
       m.params->>'season' AS season,
       m.params->>'studs' AS studs,
       m.params->>'type' AS type_id,
       m.name AS model,
       b.name AS brand
FROM {table} offers
JOIN products p ON offers.product_id = p.id
JOIN products m ON p.parent_id = m.id
JOIN products b ON m.parent_id = b.id
WHERE b.parent_id = 1
  AND b.active AND m.active
  AND b.name ILIKE %(brand)s
  AND %(pjson)s::jsonb <@ p.params
  {mjson_clause}
  {season_extra}
  AND m.params->>'type' = ANY(%(product_types)s)
  AND offers.days <= %(max_days)s
ORDER BY
  CASE WHEN {shop_expr} > 0 THEN 1 ELSE 3 END,
  offers.{pf} NULLS LAST,
  p.name
LIMIT %(limit)s
"""
        params = {
            "brand": str(brand).strip(),
            "pjson": json.dumps(pjson, ensure_ascii=False),
            "product_types": types_list,
            "max_days": int(max_days),
            "limit": int(limit),
        }
        if mjson:
            params["mjson"] = json.dumps(mjson, ensure_ascii=False)

        try:
            conn, cursor_factory = _connect(self.dsn)
            try:
                with conn.cursor(cursor_factory=cursor_factory) as cur:
                    cur.execute(sql, params)
                    rows = cur.fetchall()
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            result.error = f"ошибка Postgres: {exc}"
            return result

        seen: set[str] = set()
        hits: list[SiteListingHit] = []
        for row in rows:
            hit = _hit_from_row(row, town=town_n, include_central=include_central)
            if not hit.article or hit.article in seen:
                continue
            seen.add(hit.article)
            hits.append(hit)
        result.hits = hits
        return result

    def search_wheels(
        self,
        *,
        brand: str = "",
        width: float | int | str = "",
        diameter: float | int | str = "",
        pcd: str = "",
        et: float | int | str = "",
        dia: float | int | str = "",
        town: str = DEFAULT_TOWN,
        price_field: str = DEFAULT_PRICE_FIELD,
        limit: int = 25,
        max_days: int = 100,
        include_central: bool = False,
    ) -> SiteSearchResult:
        import json

        town_n = normalize_town(town)
        pf = resolve_price_field(price_field)
        result = SiteSearchResult(
            town=town_n,
            price_field=pf,
            category="wheels",
            product_types=(),
        )
        pjson = wheels_params_json(
            width=width, diameter=diameter, pcd=pcd, et=et, dia=dia
        )
        # PHP stores PCD as studs + circle
        if pcd and "x" in str(pcd).lower():
            left, _, right = str(pcd).lower().partition("x")
            try:
                pjson["studs"] = int(float(left.strip()))
                pjson["circle"] = float(right.strip().replace(",", "."))
                pjson.pop("pcd", None)
            except ValueError:
                pass
        if not brand and not pjson:
            result.error = "недостаточно параметров для поиска дисков"
            return result
        if not self.dsn:
            result.error = f"{ENV_DSN} не задан"
            return result

        table = offers_table(town_n)
        brand_clause = "AND b.name ILIKE %(brand)s" if brand else ""
        pjson_clause = "AND %(pjson)s::jsonb <@ p.params" if pjson else ""
        sql = f"""
SELECT offers.availability,
       offers.quantity,
       offers.days,
       offers.{pf} AS price,
       p.id, p.name, p.code, p.params,
       m.name AS model,
       b.name AS brand
FROM {table} offers
JOIN products p ON offers.product_id = p.id
JOIN products m ON p.parent_id = m.id
JOIN products b ON m.parent_id = b.id
WHERE b.parent_id = {int(WHEELS_BRAND_PARENT_ID)}
  AND b.active AND m.active
  {brand_clause}
  {pjson_clause}
  AND offers.days <= %(max_days)s
ORDER BY offers.{pf} NULLS LAST, p.name
LIMIT %(limit)s
"""
        params: dict = {"max_days": int(max_days), "limit": int(limit)}
        if brand:
            params["brand"] = str(brand).strip()
        if pjson:
            params["pjson"] = json.dumps(pjson, ensure_ascii=False)
        try:
            conn, cursor_factory = _connect(self.dsn)
            try:
                with conn.cursor(cursor_factory=cursor_factory) as cur:
                    cur.execute(sql, params)
                    rows = cur.fetchall()
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            result.error = f"ошибка Postgres: {exc}"
            return result

        hits: list[SiteListingHit] = []
        seen: set[str] = set()
        for row in rows:
            # reuse tire hit mapper; season empty for wheels
            row = dict(row)
            row.setdefault("season", "")
            row.setdefault("studs", None)
            hit = _hit_from_row(row, town=town_n, include_central=include_central)
            hit.category = "wheels"
            if not hit.article or hit.article in seen:
                continue
            seen.add(hit.article)
            hits.append(hit)
        result.hits = hits
        return result


def _with_card_text(card: SiteStockCard, *, include_price: bool = True) -> SiteStockCard:
    text = format_site_card(card, include_price=include_price)
    return SiteStockCard(
        **{**card.__dict__, "card_text": text},
    )


# Module-level convenience (matches stock_lookup.build_stock_fact style)
_default_provider = SiteCatalogProvider()


def lookup_article(
    article: str,
    *,
    town: str = DEFAULT_TOWN,
    price_field: str = DEFAULT_PRICE_FIELD,
    include_central: bool = False,
    category: str = DEFAULT_CATEGORY,
) -> SiteStockCard:
    return _default_provider.lookup_article(
        article,
        town=town,
        price_field=price_field,
        include_central=include_central,
        category=category,
    )


def search_brand_size(
    *,
    brand: str,
    width: float | int | str,
    profile: float | int | str,
    diameter: float | int | str,
    season_key: str = "",
    town: str = DEFAULT_TOWN,
    price_field: str = DEFAULT_PRICE_FIELD,
    product_types: Sequence[str] | None = None,
    category: str = DEFAULT_CATEGORY,
    limit: int = 25,
    max_days: int = 100,
    include_central: bool = False,
) -> SiteSearchResult:
    return _default_provider.search_brand_size(
        brand=brand,
        width=width,
        profile=profile,
        diameter=diameter,
        season_key=season_key,
        town=town,
        price_field=price_field,
        product_types=product_types,
        category=category,
        limit=limit,
        max_days=max_days,
        include_central=include_central,
    )


def search_wheels(
    *,
    brand: str = "",
    width: float | int | str = "",
    diameter: float | int | str = "",
    pcd: str = "",
    et: float | int | str = "",
    dia: float | int | str = "",
    town: str = DEFAULT_TOWN,
    price_field: str = DEFAULT_PRICE_FIELD,
    limit: int = 25,
    max_days: int = 100,
    include_central: bool = False,
) -> SiteSearchResult:
    return _default_provider.search_wheels(
        brand=brand,
        width=width,
        diameter=diameter,
        pcd=pcd,
        et=et,
        dia=dia,
        town=town,
        price_field=price_field,
        limit=limit,
        max_days=max_days,
        include_central=include_central,
    )


def search_from_tire_query(
    q: object,
    *,
    town: str = DEFAULT_TOWN,
    price_field: str = DEFAULT_PRICE_FIELD,
    product_types: Sequence[str] | None = None,
    limit: int = 25,
) -> SiteSearchResult:
    """Adapter for ``tire_query.TireQuery`` without importing it at module load."""
    brand = getattr(q, "brand", "") or ""
    return search_brand_size(
        brand=brand,
        width=getattr(q, "width", "") or "",
        profile=getattr(q, "profile", "") or "",
        diameter=getattr(q, "diameter", "") or "",
        season_key=getattr(q, "season_key", "") or "",
        town=town,
        price_field=price_field,
        product_types=product_types,
        limit=limit,
    )


def reset_default_provider() -> None:
    """Reload module-level provider after env change (tests / deploy)."""
    global _default_provider
    _default_provider = SiteCatalogProvider()
