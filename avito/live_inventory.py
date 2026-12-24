"""Read the actual Avito account. No write requests in this module."""
from collections import Counter
import logging
import time
from types import SimpleNamespace

LOG = logging.getLogger(__name__)


def _read(client, method, path, **kwargs):
    for attempt in range(5):
        try:
            return client.request(method, path, **kwargs)
        except RuntimeError as exc:
            if attempt == 4 or not any(code in str(exc) for code in ("429", "HTTP 502", "HTTP 503", "HTTP 504")):
                raise
            time.sleep(10 + attempt * 5)


def active_prices(client):
    prices = {}
    page = 1
    while True:
        batch = _read(client, "GET", "/core/v1/items",
                      params={"page": page, "per_page": 100, "status": "active"})["resources"]
        for row in batch:
            key = str(row["id"])
            if key in prices or row["status"] != "active":
                raise RuntimeError("Нестабильная выдача активных объявлений")
            prices[key] = row.get("price")
        if len(batch) < 100:
            break
        page += 1
        time.sleep(1.3)
    return prices


def read_active(client):
    prices = active_prices(client)
    codes = {}
    ids = list(prices)
    for start in range(0, len(ids), 100):
        batch = ids[start:start + 100]
        result = _read(client, "GET", "/autoload/v2/items/ad_ids",
                       params={"query": ",".join(batch)})
        for row in result["items"]:
            key = str(row["avito_id"])
            if key not in batch or key in codes:
                raise RuntimeError("Неоднозначный ответ ad_ids")
            codes[key] = str(row.get("ad_id") or "").strip()
        time.sleep(.65)
    if not prices or codes.keys() != prices.keys():
        raise RuntimeError("Неполный список активных Avito ID")
    return prices, codes


def read_stocks(client, ids, *, allow_partial=False, history=None):
    """Retry omitted IDs only. Missing records are never interpreted as zero."""
    ids = list(dict.fromkeys(map(str, ids)))
    result = {}

    def fetch(batch):
        t = time.monotonic()
        data = _read(client, "POST", "/stock-management/1/info",
                     json_body={"item_ids": [int(i) for i in batch]})
        rows = data.get("stocks") if isinstance(data, dict) else None
        if rows is None:
            LOG.warning("Авито не вернуло stocks для %s", batch)
            rows = []
        if not isinstance(rows, list):
            raise RuntimeError("Некорректный формат остатков Авито")
        for row in rows:
            key = str(row["item_id"])
            if key not in batch or key in result:
                raise RuntimeError("Неоднозначный ответ по остаткам")
            result[key] = row
        time.sleep(max(.01, .66 - (time.monotonic() - t)))
    for size in (10, 5, 1):
        pending = [i for i in ids if i not in result]
        if size == 1 and len(pending) > 30:
            break
        for start in range(0, len(pending), size):
            fetch(pending[start:start + size])
    missing = sorted(set(ids) - result.keys())
    if missing:
        LOG.warning("Нет ответа по %d объявлениям, первые ID: %s", len(missing), missing[:30])
        if not allow_partial or not result:
            raise RuntimeError("Неполный ответ по остаткам Авито")
        # Newly activated listings may have no stock record at all. Never
        # relax strict verification, or mask an outage for established items.
        if len(missing) > 30:
            known = {str(k) for k, row in (history or {}).items() if row.last_qty is not None}
            if not known.intersection(result) or len(known.intersection(missing)) > 30 or len(missing) > len(result):
                raise RuntimeError("Неполный ответ по остаткам Авито")
    return result


def exact_ids(codes, prefixes):
    counts = Counter(codes.values())
    result = {}
    for key, code in codes.items():
        prefix, _, article = code.partition("_")
        if prefix in prefixes and article.isdecimal():
            if counts[code] != 1:
                LOG.error("Пропуск дублирующегося кода магазина %s", code)
                continue
            result[code] = key
    return result


def observed_state(prices, stocks, targets, history):
    # A lower available balance can be a reservation. Never top it up
    # merely because Avito reports less than our previous submission.
    result = {}
    for key, target in targets.items():
        row = stocks[key]
        available = row.get("quantity")
        previous = getattr(history.get(key), "last_qty", None)
        if row.get("is_unlimited") or not row.get("is_multiple") or available is None:
            LOG.warning("Остаток требует сверки: %s", key)
            qty = target
        elif available < target and (previous is None or available < previous):
            LOG.warning("Возможная бронь: %s доступно=%s цель=%s", key, available, target)
            qty = target
        else:
            qty = available
        result[key] = SimpleNamespace(last_price=prices[key], last_qty=qty)
    return result
