"""Сборка объявлений: posting → listings SQLite → XML (без working xlsx)."""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any

import pandas as pd

from avito.autoload import (
    AUTOLOAD_PRICE_QUANTITY,
    format_autoload_quantity,
    _article_from_listing_id,
    _avito_id_for_row,
    _autoload_price,
    _format_description,
    _listing_id_for_article,
    _photo_cfg,
    _posting_sam_mb_cash_price,
    _posting_ushk_in_stock,
    _quantity_label,
    _should_replace_photo_urls,
    _shinaufa_photo_settings,
    normalize_article_id,
    posting_keep_sets,
    resolve_photos_folder,
)
from avito.autoload_xml import write_ads_xml
from avito.config import AutoloadSettings
from avito.model_descriptions import lookup_model_description
from avito.photos import (
    build_store_photo_urls,
    photo_urls_ok_for_avito_update,
    resolve_listing_photo_sets,
)
from avito.stock_db import (
    ListingDbRow,
    delete_listings_not_in,
    load_listings_map,
    replace_no_photos,
    sync_avito_ids_from_listings,
    upsert_listings,
)
from avito.stores import StoresConfig, merge_defaults
from avito.title_parse import build_multi_name_from_title, parse_title_fields
from avito.tire_catalog import (
    canonical_feed_brand_model,
    load_tire_catalog,
    normalize_title_fields,
)

LOG = logging.getLogger(__name__)


def listing_content_fingerprint(row: ListingDbRow) -> str:
    """
    Fingerprint для diff-only photo_updates: фото + ключевые поля объявления.
    Цена/qty не входят — они идут через API.
    """
    parts = [
        str(row.photo_urls or "").strip(),
        str(row.title or "").strip(),
        str(row.description_html or "").strip(),
        str(row.multi_name or "").strip(),
        str(row.brand or "").strip(),
        str(row.model or "").strip(),
        str(row.width or "").strip(),
        str(row.profile or "").strip(),
        str(row.diameter or "").strip(),
        str(row.season or "").strip(),
        str(row.load_index or "").strip(),
        str(row.speed_index or "").strip(),
        str(row.address or "").strip(),
        str(row.contact_person or "").strip(),
        str(row.phone or "").strip(),
    ]
    raw = "\n".join(parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


def filter_photo_update_rows(
    rows: list[ListingDbRow],
    state_by_avito: dict[str, Any] | None,
    state_by_listing: dict[str, Any] | None,
    *,
    force_full: bool = False,
    seed_on_empty: bool = True,
) -> tuple[list[ListingDbRow], int, list[tuple[str, str, str, str]], bool]:
    """
    Diff-only для XML photo_updates.

    Returns: (rows_to_send, skipped, seed_marks, seeded)
    seed_marks: (avito_id, listing_id, article, hash) — записать как already-sent.
    """
    if force_full or not rows:
        return list(rows), 0, [], False

    state_by_avito = state_by_avito or {}
    state_by_listing = state_by_listing or {}

    # Есть ли хоть один сохранённый photo hash?
    has_any_hash = any(
        str(getattr(s, "last_photo_hash", "") or "").strip()
        for s in list(state_by_avito.values()) + list(state_by_listing.values())
    )
    if not has_any_hash and seed_on_empty:
        seed_marks: list[tuple[str, str, str, str]] = []
        for row in rows:
            fp = listing_content_fingerprint(row)
            aid = str(row.avito_id or "").strip() or f"lid:{row.listing_id}"
            seed_marks.append((aid, row.listing_id, row.article_id, fp))
        return [], 0, seed_marks, True

    out: list[ListingDbRow] = []
    skipped = 0
    for row in rows:
        fp = listing_content_fingerprint(row)
        aid = str(row.avito_id or "").strip()
        prev = None
        if aid and aid in state_by_avito:
            prev = str(getattr(state_by_avito[aid], "last_photo_hash", "") or "").strip()
        elif row.listing_id in state_by_listing:
            prev = str(
                getattr(state_by_listing[row.listing_id], "last_photo_hash", "") or ""
            ).strip()
        if prev and prev == fp:
            skipped += 1
            continue
        out.append(row)
    return out, skipped, [], False


def listing_to_feed_row(row: ListingDbRow | dict[str, Any]) -> dict[str, Any]:
    """Listing → dict с русскими заголовками для write_ads_xml."""
    if isinstance(row, ListingDbRow):
        get = lambda k, default="": getattr(row, k, default)  # noqa: E731
        price = row.price
        in_feed = row.in_feed
    else:
        get = lambda k, default="": row.get(k, default)  # noqa: E731
        price = row.get("price")
        in_feed = bool(row.get("in_feed", True))
    del in_feed
    title = str(get("title") or "").strip()
    brand_raw = str(get("brand") or "").strip()
    model_raw = str(get("model") or "").strip()
    brand, model = canonical_feed_brand_model(
        title=title, brand=brand_raw, model=model_raw
    )
    out: dict[str, Any] = {
        "Уникальный идентификатор объявления": get("listing_id"),
        "Название объявления": title or get("title"),
        "Ссылки на фото": get("photo_urls"),
        "Описание объявления": get("description_html"),
        "Производитель": brand,
        "Модель": model,
        "Ширина профиля": get("width"),
        "Высота профиля": get("profile"),
        "Диаметр": get("diameter"),
        "Сезонность": get("season"),
        "Индекс нагрузки": get("load_index"),
        "Индекс скорости": get("speed_index"),
        "Run Flat": get("run_flat"),
        "Состояние": get("condition_val"),
        "Название мультиобъявления": get("multi_name"),
        "Соединять это объявление с другими объявлениями": get("multi_item") or "Да",
        "Количество": format_autoload_quantity(get("quantity") or AUTOLOAD_PRICE_QUANTITY),
        "Контактное лицо": get("contact_person"),
        "Номер телефона": get("phone"),
        "Адрес": get("address"),
        "Способ связи": get("contact_method"),
        "Название компании": get("company"),
        "Почта": get("email"),
        "Способ размещения": get("listing_fee"),
        "Категория": get("category"),
        "Вид товара": get("goods_type"),
        "Вид объявления": get("ad_type"),
        "Тип товара": get("product_type"),
        "Бесплатный шиномонтаж": get("free_tire_fitting"),
        "Целевая аудитория": get("audience"),
    }
    avito_id = str(get("avito_id") or "").strip()
    if avito_id and avito_id.lower() != "nan":
        out["Номер объявления на Авито"] = avito_id.split(".")[0]
    if price is not None and str(price).strip() != "":
        try:
            out["Цена"] = int(float(price))
        except (TypeError, ValueError):
            pass
    return {k: v for k, v in out.items() if v is not None and str(v).strip() != ""}


def _merge_photo_urls(
    *,
    existing: str,
    resolved: str,
    source: str,
) -> tuple[str, str]:
    """
    Не затираем сохранённые CDN/наши URL пустым resolver'ом.
    Фото артикула всегда побеждает; модель не трогает Avito CDN.
    """
    existing = str(existing or "").strip()
    resolved = str(resolved or "").strip()
    if resolved:
        if not existing or _should_replace_photo_urls(existing, source=source):
            return resolved, source or "resolved"
        return existing, "preserved"
    if existing:
        return existing, "preserved"
    return "", ""


def build_listings_from_posting(
    *,
    conn,
    posting_df: pd.DataFrame,
    cfg: AutoloadSettings,
    stores: StoresConfig,
    model_descriptions: dict[str, str],
    avito_ids: dict[str, str],
    project_root: Path,
    wheels_cfg: Any = None,
) -> dict[str, Any]:
    """
    Пересобрать listings из posting + photos + descriptions.
    Возвращает stats и списки new / photo_updates (ListingDbRow).

    wheels_cfg — опционально (совместимость с build_autoload); фильтрация
    дисков из публичного XML делается в write_listing_feeds(exclude_product_types).
    """
    _ = wheels_cfg
    root = project_root
    local_photos = resolve_photos_folder(cfg, root)
    tire_cat = load_tire_catalog(str(root / "data" / "avito_tire_catalog.json"))
    existing_map = load_listings_map(conn)

    photos_missing: list[dict] = []
    missing_models: dict[str, dict] = {}
    built: list[ListingDbRow] = []
    keep_ids: set[str] = set()

    stats = {
        "updated": 0,
        "appended": 0,
        "skipped": 0,
        "skipped_no_photos": 0,
        "model_photo_fallback": 0,
        "removed": 0,
        "photos_preserved": 0,
    }

    for _, post in posting_df.iterrows():
        if post.get("дубликат_остаток") is True or str(
            post.get("дубликат_остаток")
        ).lower() == "true":
            stats["skipped"] += 1
            continue

        nom = str(post.get("номенклатура", "")).strip()
        if not nom:
            stats["skipped"] += 1
            continue

        article = normalize_article_id(post.get("артикул", ""))
        price = post.get("recommended_price")
        if not article or pd.isna(price):
            stats["skipped"] += 1
            continue
        price_int = _autoload_price(price)

        fields = normalize_title_fields(
            parse_title_fields(nom), title=nom, catalog=tire_cat
        )
        if not str(fields.get("brand") or "").strip() or not str(
            fields.get("model") or ""
        ).strip():
            stats["skipped_bad_params"] = stats.get("skipped_bad_params", 0) + 1
            continue
        resolved_photos = resolve_listing_photo_sets(
            local_photos,
            article,
            stores.prefixes,
            layout=cfg.photo_layout,
            prefix_in_filename=cfg.photo_store_prefix_in_filename,
            brand=fields.get("brand", ""),
            model=fields.get("model", ""),
            model_fallback=cfg.model_photo_fallback,
            article_first=cfg.photo_article_first,
            legacy_unprefixed_prefix=stores.legacy_unprefixed_store,
            max_count=int(cfg.image_count or 0),
            jpeg_quality=cfg.jpeg_quality,
            contributors_prefix=cfg.contributors_prefix,
            shinaufa_model_photos=_shinaufa_photo_settings(cfg, project_root=root),
        )
        store_photo_sets = list(resolved_photos.store_sets)
        if resolved_photos.source == "model":
            stats["model_photo_fallback"] += 1

        # Один артикул → одно объявление (победитель фото / legacy store)
        if store_photo_sets:
            sp = store_photo_sets[0]
            store = stores.get(sp.prefix)
            if not store and stores.stores:
                store = stores.stores[0]
            if not store:
                stats["skipped"] += 1
                continue
            listing_id = store.listing_id(article)
            photos_resolved = build_store_photo_urls(
                sp,
                _photo_cfg(cfg),
                article=article,
                layout=cfg.photo_layout,
                photos_root=local_photos,
            )
            photo_source = resolved_photos.source
        else:
            listing_id = _listing_id_for_article(article, stores)
            photos_resolved = ""
            photo_source = ""
            prefix = listing_id.split("_", 1)[0] if "_" in listing_id else ""
            store = stores.get(prefix) if prefix else None
            if not store and stores.stores:
                store = stores.stores[0]
            if not store:
                stats["skipped"] += 1
                continue

        prev = existing_map.get(listing_id)
        # Сохранить listing_id если уже был другой префикс для артикула
        if prev is None:
            for lid, row in existing_map.items():
                if row.article_id == article:
                    prev = row
                    listing_id = lid
                    break

        photo_urls, photos_kind = _merge_photo_urls(
            existing=prev.photo_urls if prev else "",
            resolved=photos_resolved,
            source=photo_source,
        )
        if photos_kind == "preserved":
            stats["photos_preserved"] += 1

        if cfg.skip_without_photos and not photo_urls:
            reason = "нет фото (артикул / модель на диске / shinaufa)"
            if cfg.verify_photos_on_disk and not local_photos:
                reason = "папка фото не найдена"
            photos_missing.append(
                {
                    "артикул": article,
                    "номенклатура": nom,
                    "магазины": ", ".join(stores.prefixes),
                    "проблема": reason,
                }
            )
            stats["skipped"] += 1
            stats["skipped_no_photos"] += 1
            continue

        model_key = " ".join(
            x for x in (fields.get("brand", ""), fields.get("model", "")) if x
        ).strip()
        model_desc = lookup_model_description(
            model_descriptions,
            nomenclature=nom,
            brand=fields.get("brand", ""),
            model=fields.get("model", ""),
        )
        if model_key and not model_desc:
            missing_models[model_key] = {
                "модель": model_key,
                "бренд": fields.get("brand", ""),
                "model": fields.get("model", ""),
                "пример_номенклатуры": nom,
            }

        stock_qty = _quantity_label(
            str(post.get("количество", "")),
            max_quantity=cfg.max_listing_quantity,
        )
        row_defaults = merge_defaults(cfg.defaults, store)
        description = _format_description(
            cfg.description_html,
            nomenclature=nom,
            article=article,
            price=price_int,
            quantity=stock_qty,
            model_description=model_desc,
            store_pitch=cfg.store_pitch_html,
            store_defaults=row_defaults,
            ushk_in_stock=_posting_ushk_in_stock(post),
            sam_mb_cash_price=_posting_sam_mb_cash_price(post),
        )
        multi_name = build_multi_name_from_title(nom)
        avito_id = _avito_id_for_row(listing_id, article, avito_ids)
        if not avito_id and prev and prev.avito_id:
            avito_id = prev.avito_id

        listing = ListingDbRow(
            listing_id=listing_id,
            article_id=article,
            avito_id=avito_id or "",
            title=nom,
            price=float(price_int),
            photo_urls=photo_urls,
            description_html=description,
            store_key=store.prefix,
            brand=fields.get("brand", ""),
            model=fields.get("model", ""),
            width=fields.get("width", ""),
            profile=fields.get("profile", ""),
            diameter=fields.get("diameter", ""),
            season=fields.get("season", ""),
            load_index=fields.get("load_index", ""),
            speed_index=fields.get("speed_index", ""),
            run_flat=row_defaults.get("run_flat", "Нет"),
            condition_val=row_defaults.get("condition", "Новое"),
            multi_name=multi_name,
            multi_item="Да",
            quantity=AUTOLOAD_PRICE_QUANTITY,
            photos_kind=photos_kind or photo_source,
            contact_person=row_defaults.get("contact_person", ""),
            phone=row_defaults.get("phone", ""),
            address=row_defaults.get("address", ""),
            contact_method=row_defaults.get("contact_method", ""),
            company=row_defaults.get("company", ""),
            email=row_defaults.get("email", ""),
            listing_fee=row_defaults.get("listing_type", ""),
            category=row_defaults.get("category", ""),
            goods_type=row_defaults.get("goods_type", ""),
            ad_type=row_defaults.get("ad_type", ""),
            product_type=row_defaults.get("product_type", ""),
            free_tire_fitting=row_defaults.get("free_mounting", ""),
            audience=row_defaults.get("audience", ""),
            in_feed=True,
        )
        keep_ids.add(listing_id)
        if prev is None:
            stats["appended"] += 1
        else:
            stats["updated"] += 1
        built.append(listing)

    if cfg.close_not_in_goods:
        keep_articles, _keep_titles, keep_listing_ids = posting_keep_sets(
            posting_df, stores
        )
        # Оставить только то, что собрали из posting (+ id из keep sets)
        keep_ids |= {lid for lid in keep_listing_ids if lid in existing_map}
        # Не оставляем строки без фото вне built
        keep_ids = {r.listing_id for r in built}
        removed_n = delete_listings_not_in(conn, keep_ids)
        stats["removed"] = removed_n
    else:
        keep_ids = {r.listing_id for r in built}
        # не трогаем чужие listing_id

    n_up = upsert_listings(conn, built)
    sync_avito_ids_from_listings(conn)
    replace_no_photos(conn, photos_missing)

    new_rows: list[ListingDbRow] = []
    photo_rows: list[ListingDbRow] = []
    for row in built:
        if not row.avito_id:
            new_rows.append(row)
        elif photo_urls_ok_for_avito_update(row.photo_urls, row.article_id):
            photo_rows.append(row)

    stats["listings_upserted"] = n_up
    stats["new_count"] = len(new_rows)
    stats["photo_updates_count"] = len(photo_rows)
    stats["photo_updates_candidates"] = len(photo_rows)
    stats["photos_missing"] = photos_missing
    stats["missing_models"] = list(missing_models.values())
    stats["photos_dir"] = str(local_photos) if local_photos else ""
    stats["new_rows"] = new_rows
    stats["photo_rows"] = photo_rows
    stats["all_rows"] = built
    return stats


def write_listing_feeds(
    *,
    new_rows: list[ListingDbRow],
    photo_rows: list[ListingDbRow],
    new_feed_path: Path | None,
    photo_updates_path: Path | None,
    exclude_product_types: set[str] | None = None,
) -> tuple[int, int]:
    """Записать XML-фиды new / photo_updates."""
    exclude = {str(x).strip() for x in (exclude_product_types or set()) if str(x).strip()}

    def _keep(row: ListingDbRow) -> bool:
        if not exclude:
            return True
        pt = str(getattr(row, "product_type", "") or "").strip()
        return pt not in exclude

    new_rows = [r for r in new_rows if _keep(r)]
    photo_rows = [r for r in photo_rows if _keep(r)]

    n_new = 0
    n_photo = 0
    if new_feed_path:
        new_feed_path = Path(new_feed_path)
        if new_feed_path.suffix.lower() != ".xml":
            new_feed_path = new_feed_path.with_suffix(".xml")
        n_new = write_ads_xml([listing_to_feed_row(r) for r in new_rows], new_feed_path)
        LOG.info("XML новые: %s → %s", n_new, new_feed_path)
    if photo_updates_path:
        photo_updates_path = Path(photo_updates_path)
        if photo_updates_path.suffix.lower() != ".xml":
            photo_updates_path = photo_updates_path.with_suffix(".xml")
        n_photo = write_ads_xml(
            [listing_to_feed_row(r) for r in photo_rows], photo_updates_path
        )
        LOG.info("XML обновление фото: %s → %s", n_photo, photo_updates_path)
    return n_new, n_photo


def merge_listing_xml_feeds(
    sources: list[Path],
    output_path: Path,
    *,
    skip_ids: set[str] | None = None,
) -> int:
    """Склеить XML-фиды (уникальность по Id, последний побеждает)."""
    from xml.etree import ElementTree as ET

    skip = {normalize_article_id(x) for x in (skip_ids or set()) if str(x).strip()}
    skipped_n = 0
    by_id: dict[str, dict[str, Any]] = {}
    orphan: list[dict[str, Any]] = []
    for path in sources:
        p = Path(path)
        if not p.is_file():
            continue
        if p.suffix.lower() == ".xml":
            try:
                tree = ET.parse(p)
            except ET.ParseError:
                continue
            for ad in tree.getroot().findall("Ad"):
                row: dict[str, Any] = {}
                lid = ""
                for child in list(ad):
                    tag = child.tag
                    if tag == "Images":
                        urls = [
                            (img.get("url") or "").strip()
                            for img in child.findall("Image")
                            if (img.get("url") or "").strip()
                        ]
                        if urls:
                            row["Ссылки на фото"] = " | ".join(urls)
                        continue
                    text = (child.text or "").strip()
                    if not text:
                        continue
                    # обратный map минимальный — write_ads_xml понимает английские через aliases?
                    # Проще: передаём английские теги как ключи, если _HEADER_TO_TAG их знает
                    row[tag] = text
                    if tag == "Id":
                        lid = normalize_article_id(text)
                # write_ads_xml/_row_to_tags ожидает русские ИЛИ ключи из _HEADER_TO_TAG
                # Английские теги не в _HEADER_TO_TAG как ключи (кроме MultiItem/MultiName/AvitoId)
                # Переложим в русские через обратный словарь:
                row = _english_tags_to_russian(row)
                if lid and lid in skip:
                    skipped_n += 1
                    continue
                brand = str(row.get("Производитель") or row.get("RimBrand") or "").strip()
                model = str(row.get("Модель") or row.get("RimModel") or "").strip()
                title = str(
                    row.get("Название объявления") or row.get("Title") or ""
                ).strip()
                if not ((brand and model) or title):
                    skipped_n += 1
                    continue
                if lid:
                    by_id[lid] = row
                else:
                    orphan.append(row)
        else:
            raise RuntimeError(
                f"Excel feed merge удалён: {p.name}. Пересоберите XML через build_autoload."
            )
    if skipped_n:
        LOG.info("merge XML: пропущено без brand/model/title=%s", skipped_n)
    rows = list(by_id.values()) + orphan
    return write_ads_xml(rows, output_path)


_TAG_TO_RU: dict[str, str] = {
    "Id": "Уникальный идентификатор объявления",
    "AvitoId": "Номер объявления на Авито",
    "ListingFee": "Способ размещения",
    "ManagerName": "Контактное лицо",
    "ContactPhone": "Номер телефона",
    "Address": "Адрес",
    "ContactMethod": "Способ связи",
    "Category": "Категория",
    "Description": "Описание объявления",
    "Title": "Название объявления",
    "Price": "Цена",
    "FreeTireFitting": "Бесплатный шиномонтаж",
    "GoodsType": "Вид товара",
    "AdType": "Вид объявления",
    "ProductType": "Тип товара",
    "MultiItem": "Соединять это объявление с другими объявлениями",
    "MultiName": "Название мультиобъявления",
    "Brand": "Производитель",
    "Model": "Модель",
    "RimBrand": "RimBrand",
    "RimModel": "RimModel",
    "TireSectionWidth": "Ширина профиля",
    "TireAspectRatio": "Высота профиля",
    "RimDiameter": "Диаметр",
    "TireType": "Сезонность",
    "LoadIndex": "Индекс нагрузки",
    "Quantity": "Количество",
    "SpeedIndex": "Индекс скорости",
    "RunFlat": "Run Flat",
    "Condition": "Состояние",
    "Audience": "Целевая аудитория",
    "Email": "Почта",
    "CompanyName": "Название компании",
}


def _english_tags_to_russian(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if k == "Ссылки на фото":
            out[k] = v
            continue
        ru = _TAG_TO_RU.get(k, k)
        out[ru] = v
    return out
