import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from xml.etree import ElementTree as ET

from avito.live_inventory import exact_ids, observed_state, read_stocks
from avito.build_listings import merge_listing_xml_feeds
from avito.sync_listings import sync_listings, SyncItem
from avito.feed_skip import harvest_failed_ad_ids
from avito.avito_api import fetch_avito_ids_from_report_items
from avito.tire_catalog import load_tire_catalog, match_model


class LiveTest(unittest.TestCase):
    def test_exact(self):
        codes = {"1": "pg_10", "2": "100", "3": "md_20", "4": "md_20"}
        self.assertEqual(exact_ids(codes, ("md", "pg")), {"pg_10": "1"})

    def test_reservation(self):
        stocks = {"1": dict(quantity=5, is_multiple=True, is_unlimited=False)}
        for old, expected in [(8, 8), (5, 5), (None, 8)]:
            s = observed_state({"1": 44}, stocks, {"1": 8},
                               {"1": SimpleNamespace(last_qty=old)})
            self.assertEqual(s["1"].last_qty, expected)

    @patch("avito.live_inventory.time.sleep")
    def test_partial_read(self, sleep):
        client = Mock()
        client.request.return_value = {"stocks": []}
        with self.assertRaises(RuntimeError):
            read_stocks(client, ["100"])

    @patch("avito.live_inventory.time.sleep")
    def test_retry_omitted_ids_only(self, sleep):
        client = Mock()
        client.request.side_effect = [
            {"stocks": [{"item_id": 1, "quantity": 0}]}, {},
            {"stocks": [{"item_id": 2, "quantity": 3}]},
        ]
        result = read_stocks(client, ["1", "2"])
        self.assertEqual([x.kwargs["json_body"]["item_ids"] for x in client.request.call_args_list],
                         [[1, 2], [2], [2]])
        self.assertEqual(result["1"]["quantity"], 0)
        self.assertEqual(result["2"]["quantity"], 3)

    @patch("avito.live_inventory.time.sleep")
    def test_partial_never_invents_balance(self, sleep):
        client = Mock()
        client.request.side_effect = [{"stocks": [{"item_id": 1}]}, {}, {"stocks": []}]
        self.assertEqual(set(read_stocks(client, ["1", "2"], allow_partial=True)), {"1"})
        client.request.side_effect = [{}, {}, {}]
        with self.assertRaises(RuntimeError):
            read_stocks(client, ["1"], allow_partial=True)

    @patch("avito.sync_listings.update_stocks", return_value=[])
    @patch("avito.sync_listings.update_item_price")
    def test_missing_ack(self, price, stocks):
        stats, _, sent = sync_listings(Mock(), [SyncItem("pg_1", "1", 23, 100, 4)], price_pause_sec=0)
        self.assertEqual((stats.stocks_failed, sent), (1, []))

    def test_pages(self):
        def read(method, path, params):
            page = params["page"]
            return {"meta": {"pages": 2}, "items": [
                {"ad_id": f"pg_{page}", "avito_id": 10 + page,
                 "section": {"slug": "error_description"}}]}
        client = Mock()
        client.request.side_effect = read
        self.assertEqual(harvest_failed_ad_ids(client, upload_id=1)[0], {"pg_0","pg_1"})
        self.assertEqual(fetch_avito_ids_from_report_items(client, report_id=1, per_page=1),
                         {"pg_0": 10, "pg_1": 11})

    def test_preserve_missing_listing(self):
        from avito.stock_db import (stock_connection, load_avito_ids_map,
                                    replace_avito_ids, sync_avito_ids_from_listings)
        with TemporaryDirectory() as tmp, stock_connection(Path(tmp) / "db") as db:
            replace_avito_ids(db, {"pg_20": "1234"})
            sync_avito_ids_from_listings(db)
            self.assertEqual(load_avito_ids_map(db)["pg_20"], "1234")
