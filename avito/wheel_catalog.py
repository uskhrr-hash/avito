"""Справочник Avito для дисков (бренд/модель) — тот же JSON, что и шины."""
from __future__ import annotations

import re

from avito.tire_catalog import TireCatalog, _norm, match_model

# ERP / склад → каноническое имя бренда в avito_tire_catalog.json
WHEEL_BRAND_ALIASES: dict[str, str] = {
    "кик": "K&K",
    "киk": "K&K",
    "kik": "K&K",
    "скад": "SKAD Original",
    "skad": "SKAD Original",
    "ifree": "iFree Original",
    "carwel": "Carwel",
    "карвел": "Carwel",
    "trebl": "TREBL",
    "kdw": "KDW",
    "khomen wheels": "Khomen Wheels",
    "khomen": "Khomen Wheels",
    "x'trike": "X'trike",
    "xtrike": "X'trike",
    "x trike": "X'trike",
    "magnetto": "Magnetto",
    "тзск": "ТЗСК",
    "tzsk": "ТЗСК",
    "tech line": "Tech Line",
}

# Явные модели, если match_model не находит (soft-ключ → канон из справочника).
_WHEEL_MODEL_ALIASES: dict[str, str] = {
    "kl 375": "KL-375 (18_Jolion)",
    "kl-375": "KL-375 (18_Jolion)",
}


def normalize_wheel_brand(brand: str, catalog: TireCatalog) -> str:
    raw = str(brand or "").strip()
    if not raw:
        return ""
    low = _norm(raw)
    alias = WHEEL_BRAND_ALIASES.get(low)
    if alias:
        canon = catalog.brands_by_norm.get(_norm(alias))
        if canon:
            return canon
    if low in catalog.brands_by_norm:
        return catalog.brands_by_norm[low]
    for norm_b, canon in catalog.brands_by_norm.items():
        if low == norm_b or low.startswith(norm_b + " "):
            if len(norm_b) >= max(3, len(low) - 2):
                return canon
    return raw


def _resolve_wheel_model_alias(model: str, catalog: TireCatalog) -> str:
    from avito.tire_catalog import _soft_model_key

    soft = _soft_model_key(model)
    target = _WHEEL_MODEL_ALIASES.get(soft)
    if not target:
        return ""
    if _norm(target) in catalog.models_by_norm:
        return catalog.models_by_norm[_norm(target)]
    soft_t = _soft_model_key(target)
    return catalog.models_by_soft.get(soft_t, "")


def normalize_wheel_avito_fields(
    brand: str,
    model: str,
    catalog: TireCatalog | None,
) -> tuple[str, str]:
    if catalog is None:
        return str(brand or "").strip(), str(model or "").strip()
    b = normalize_wheel_brand(brand, catalog)
    m_raw = str(model or "").strip()
    m = _resolve_wheel_model_alias(m_raw, catalog)
    if not m:
        m = match_model(m_raw, b, catalog)
    if not m:
        m = match_model(m_raw, brand, catalog)
    if not m:
        m = m_raw
    return b, m


_DECIMAL_COMMA_IN_TITLE = re.compile(r"(?<=\d),(?=\d)")


def normalize_wheel_title_for_avito(title: str) -> str:
    """Avito 2204: запятая в размере (6,5x16 / 5x114,3) часто ломает Title."""
    return _DECIMAL_COMMA_IN_TITLE.sub(".", str(title or "").strip())
