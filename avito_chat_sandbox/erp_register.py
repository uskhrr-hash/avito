"""ERP logistics.register lookup for Avito chat (УШК lines only, one article)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent

# store_key → короткий адрес (fallback, если stores.yaml без address)
STORE_ADDRESSES: dict[str, str] = {
    "md": "Менделеева 21",
    "pg": "Пугачева 15/1",
}

DEFAULT_USHK_PREFIX = "УШК"

_ARTICLE_QUERY = """
select p.name as product, cast(r.product_id as text) as product_id,
       s.name as supplier, r.price, r.quantity
from logistics.register r
join products p on r.product_id = p.id
join products m on p.parent_id = m.id
join products b on m.parent_id = b.id
join logistics.suppliers s on r.supplier_id = s.id
where b.parent_id = 1 and m.params->>'type' in ('2', '3')
  and cast(r.product_id as text) = %s
"""


MODE_PICKUP = "pickup"
MODE_BRING_NEXT_WORKDAY = "bring_next_workday"

DEFAULT_BLAGOVAR_REPLY = (
    "колёса на складе, можем привезти на следующий рабочий день"
)


@dataclass(frozen=True)
class UshkLine:
    supplier: str
    quantity: float
    address: str  # human label for pickup; empty for bring_next_workday
    mode: str = MODE_PICKUP
    reply_hint: str = ""  # for bring_next_workday


def _clean_article(value: Any) -> str:
    s = str(value or "").strip()
    if not s or s.lower() == "nan":
        return ""
    if s.endswith(".0"):
        try:
            return str(int(float(s)))
        except ValueError:
            pass
    return s


def _parse_quantity(value: Any) -> float:
    s = str(value or "").strip().replace(",", ".")
    if not s or s.lower() == "nan":
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _short_address(full: str) -> str:
    s = (full or "").strip()
    m = re.search(
        r"(Менделеева|Пугачева)[,\s]*(\d+(?:/\d+)?)",
        s,
        re.IGNORECASE,
    )
    if m:
        return f"{m.group(1)} {m.group(2)}"
    return ""


def candidate_secrets_paths() -> list[Path]:
    env_path = (os.environ.get("AVITO_SECRETS") or os.environ.get("SECRETS_FILE") or "").strip()
    out: list[Path] = []
    if env_path:
        out.append(Path(env_path))
    out.extend(
        [
            ROOT.parent / "secrets.local.yaml",
            ROOT.parent / "avito_stock_migrate" / "secrets.local.yaml",
            Path("/opt/avito_tires_parser/secrets.local.yaml"),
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


def load_db_secrets() -> dict[str, Any]:
    """Load secrets.local.yaml that has a usable `db` section (no passwords returned to caller logs)."""
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("Установите PyYAML") from exc
    for path in candidate_secrets_paths():
        if not path.is_file():
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except OSError:
            continue
        if not isinstance(data, dict):
            continue
        db = data.get("db") or {}
        if not isinstance(db, dict):
            continue
        required = ("host", "port", "database", "user", "password")
        if all(str(db.get(k, "")).strip() for k in required):
            return data
    raise FileNotFoundError(
        "secrets.local.yaml с секцией db не найден "
        "(AVITO_SECRETS / рядом с проектом / /opt/avito_tires_parser/)"
    )


def _ushk_warehouses_yaml_path() -> Optional[Path]:
    for path in (
        ROOT / "knowledge" / "ushk_warehouses.yaml",
        Path("/opt/avito_tires_parser/avito_chat_sandbox/knowledge/ushk_warehouses.yaml"),
    ):
        if path.is_file():
            return path
    return None


def _stores_yaml_candidates() -> list[Path]:
    return [
        ROOT.parent / "avito_stock_migrate" / "_pull" / "stores.yaml",
        Path("/opt/avito_tires_parser/stores.yaml"),
        Path("/opt/avito_tires_parser/_pull/stores.yaml"),
        ROOT / "knowledge" / "stores.yaml",
    ]


@dataclass(frozen=True)
class WarehouseMeta:
    address: str
    mode: str = MODE_PICKUP
    reply: str = ""
    city: str = "Уфа"


def _format_pickup_label(city: str, street: str) -> str:
    city_s = (city or "Уфа").strip()
    street_s = (street or "").strip()
    if not street_s:
        return city_s
    if street_s.casefold().startswith(city_s.casefold()):
        return street_s
    return f"{city_s}, {street_s}"


def _city_for_supplier_name(
    supplier: str,
    *,
    default_city: str = "Уфа",
    city_rules: Optional[list[dict[str, str]]] = None,
) -> str:
    name = str(supplier or "")
    for rule in city_rules or []:
        match = str(rule.get("match") or "").strip()
        if match and match.casefold() in name.casefold():
            return str(rule.get("city") or default_city).strip() or default_city
    return default_city


def load_warehouse_meta() -> tuple[
    dict[str, WarehouseMeta],
    list[dict[str, str]],
    str,
    list[dict[str, str]],
]:
    """Exact supplier → meta; specials; default_city; city substring rules."""
    by_name: dict[str, WarehouseMeta] = {}
    specials: list[dict[str, str]] = []
    default_city = "Уфа"
    city_rules: list[dict[str, str]] = [
        {"match": "Водолаженко", "city": "Стерлитамак"},
        {"match": "Раевск", "city": "Стерлитамак"},
    ]

    by_name.update(
        {
            "УШК Менделеева": WarehouseMeta(
                address=_format_pickup_label("Уфа", STORE_ADDRESSES["md"]),
                city="Уфа",
            ),
            "УШК Пугачева": WarehouseMeta(
                address=_format_pickup_label("Уфа", STORE_ADDRESSES["pg"]),
                city="Уфа",
            ),
        }
    )

    try:
        import yaml
    except ImportError:
        specials.append(
            {
                "match": "Благовар",
                "mode": MODE_BRING_NEXT_WORKDAY,
                "reply": DEFAULT_BLAGOVAR_REPLY,
            }
        )
        return by_name, specials, default_city, city_rules

    path = _ushk_warehouses_yaml_path()
    data: dict[str, Any] = {}
    if path:
        try:
            loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if isinstance(loaded, dict):
                data = loaded
        except OSError:
            data = {}

    if data:
        default_city = str(data.get("default_city") or default_city).strip() or "Уфа"
        raw_city_rules = data.get("city_by_name_substring")
        if isinstance(raw_city_rules, list) and raw_city_rules:
            city_rules = []
            for item in raw_city_rules:
                if isinstance(item, dict) and str(item.get("match") or "").strip():
                    city_rules.append(
                        {
                            "match": str(item.get("match")).strip(),
                            "city": str(item.get("city") or default_city).strip(),
                        }
                    )
        warehouses = data.get("warehouses")
        if isinstance(warehouses, dict):
            for name, block in warehouses.items():
                key = str(name or "").strip()
                if not key:
                    continue
                if isinstance(block, str):
                    city = _city_for_supplier_name(
                        key, default_city=default_city, city_rules=city_rules
                    )
                    by_name[key] = WarehouseMeta(
                        address=_format_pickup_label(city, block.strip()),
                        city=city,
                    )
                    continue
                if not isinstance(block, dict):
                    continue
                mode = str(block.get("mode") or MODE_PICKUP).strip() or MODE_PICKUP
                street = str(block.get("address") or "").strip()
                city = str(block.get("city") or "").strip() or _city_for_supplier_name(
                    key, default_city=default_city, city_rules=city_rules
                )
                reply = str(block.get("reply") or "").strip()
                if mode == MODE_BRING_NEXT_WORKDAY and not reply:
                    reply = DEFAULT_BLAGOVAR_REPLY
                label = (
                    ""
                    if mode == MODE_BRING_NEXT_WORKDAY
                    else _format_pickup_label(city, street)
                )
                by_name[key] = WarehouseMeta(
                    address=label,
                    mode=mode,
                    reply=reply,
                    city=city,
                )
        raw_specials = data.get("special_name_substrings")
        if isinstance(raw_specials, list):
            for item in raw_specials:
                if not isinstance(item, dict):
                    continue
                match = str(item.get("match") or "").strip()
                if not match:
                    continue
                specials.append(
                    {
                        "match": match,
                        "mode": str(item.get("mode") or MODE_BRING_NEXT_WORKDAY).strip(),
                        "reply": str(item.get("reply") or DEFAULT_BLAGOVAR_REPLY).strip(),
                    }
                )

    for stores_path in _stores_yaml_candidates():
        if not stores_path.is_file():
            continue
        try:
            stores_data = yaml.safe_load(stores_path.read_text(encoding="utf-8")) or {}
        except OSError:
            continue
        stores = stores_data.get("stores") if isinstance(stores_data, dict) else None
        if not isinstance(stores, list):
            continue
        for block in stores:
            if not isinstance(block, dict):
                continue
            ushk_name = str(block.get("ushk_supplier") or "").strip()
            street = _short_address(str(block.get("address") or "")) or str(
                block.get("address") or ""
            ).strip()
            if ushk_name and street:
                existing = by_name.get(ushk_name)
                if existing and existing.mode == MODE_BRING_NEXT_WORKDAY:
                    continue
                by_name[ushk_name] = WarehouseMeta(
                    address=_format_pickup_label("Уфа", street),
                    mode=MODE_PICKUP,
                    city="Уфа",
                )
        break

    if not any("благовар" in s.get("match", "").casefold() for s in specials):
        specials.append(
            {
                "match": "Благовар",
                "mode": MODE_BRING_NEXT_WORKDAY,
                "reply": DEFAULT_BLAGOVAR_REPLY,
            }
        )
    return by_name, specials, default_city, city_rules


def resolve_warehouse_meta(supplier: str) -> WarehouseMeta:
    """Map ERP УШК name → «Город, улица» / bring_next_workday."""
    name = str(supplier or "").strip()
    by_name, specials, default_city, city_rules = load_warehouse_meta()
    for rule in specials:
        if rule["match"].casefold() in name.casefold():
            return WarehouseMeta(
                address="",
                mode=rule.get("mode") or MODE_BRING_NEXT_WORKDAY,
                reply=rule.get("reply") or DEFAULT_BLAGOVAR_REPLY,
                city=default_city,
            )
    if name in by_name:
        return by_name[name]
    city = _city_for_supplier_name(
        name, default_city=default_city, city_rules=city_rules
    )
    if name.upper().startswith(DEFAULT_USHK_PREFIX.upper()):
        rest = name[len(DEFAULT_USHK_PREFIX) :].strip(" -–—")
        if rest:
            return WarehouseMeta(
                address=_format_pickup_label(city, rest),
                mode=MODE_PICKUP,
                city=city,
            )
    return WarehouseMeta(
        address=_format_pickup_label(city, name or "склад"),
        mode=MODE_PICKUP,
        city=city,
    )


def is_ushk_supplier(supplier: str, *, prefix: str = DEFAULT_USHK_PREFIX) -> bool:
    return str(supplier or "").strip().startswith(prefix)


def fetch_ushk_lines(
    article: str,
    *,
    ushk_prefix: str = DEFAULT_USHK_PREFIX,
    secrets: Optional[dict[str, Any]] = None,
) -> tuple[list[UshkLine], str]:
    """Query ERP for one article; return УШК lines with qty>0.

    Returns (lines, error). On success error is "".
    """
    art = _clean_article(article)
    if not art:
        return [], "артикул пуст"

    try:
        sec = secrets if secrets is not None else load_db_secrets()
    except Exception as exc:  # noqa: BLE001 — surface as soft failure for chat
        return [], f"секреты ERP: {exc}"

    d_cfg = sec.get("db") or {}
    try:
        import psycopg2
    except ImportError as exc:
        return [], f"psycopg2 недоступен: {exc}"

    try:
        conn = psycopg2.connect(
            host=str(d_cfg["host"]),
            port=int(d_cfg["port"]),
            dbname=str(d_cfg["database"]),
            user=str(d_cfg["user"]),
            password=str(d_cfg["password"]),
            connect_timeout=8,
        )
    except Exception as exc:  # noqa: BLE001
        return [], f"ERP недоступен: {exc}"

    rows: list[tuple[Any, ...]] = []
    try:
        with conn.cursor() as cur:
            cur.execute(_ARTICLE_QUERY, (art,))
            rows = cur.fetchall()
    except Exception as exc:  # noqa: BLE001
        return [], f"ошибка запроса ERP: {exc}"
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass

    # aggregate qty per supplier
    qty_by_supplier: dict[str, float] = {}
    for _product, product_id, supplier, _price, quantity in rows:
        if _clean_article(product_id) != art:
            continue
        name = str(supplier or "").strip()
        if not is_ushk_supplier(name, prefix=ushk_prefix):
            continue
        qty = _parse_quantity(quantity)
        if qty <= 0:
            continue
        qty_by_supplier[name] = qty_by_supplier.get(name, 0.0) + qty

    lines: list[UshkLine] = []
    for name, qty in sorted(qty_by_supplier.items(), key=lambda x: x[0]):
        meta = resolve_warehouse_meta(name)
        lines.append(
            UshkLine(
                supplier=name,
                quantity=qty,
                address=meta.address if meta.mode == MODE_PICKUP else "",
                mode=meta.mode,
                reply_hint=meta.reply if meta.mode == MODE_BRING_NEXT_WORKDAY else "",
            )
        )
    return lines, ""


def fmt_qty(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return str(value)
