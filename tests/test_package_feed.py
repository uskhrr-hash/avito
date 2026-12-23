import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from avito.tire_catalog import canonical_feed_brand_model
from scripts.publish_avito_feed import check_package_feed, reconcile_tires


class PackageTests(unittest.TestCase):
    def test_reconcile(self):
        import sqlite3
        import xml.etree.ElementTree as ET
        from contextlib import closing

        with TemporaryDirectory() as folder, closing(sqlite3.connect(":memory:")) as conn:
            conn.executescript("""
                CREATE TABLE avito_ids(article);
                INSERT INTO avito_ids VALUES ('pg_2');
                CREATE TABLE stock_items(article, source, kind, quantity);
                INSERT INTO stock_items VALUES (2,'db:erp','tire',4),(3,'db:erp','tire',4),
                    (4,'db:erp','tire',4),(5,'db:erp','tire',4);
                CREATE TABLE posting_items(article,recommended_price,quantity,ushk_in_stock,kind,duplicate);
                INSERT INTO posting_items VALUES (1,900,4,0,'tire',0),(2,900,4,1,'tire',0),
                    (3,900,3,1,'tire',0),(4,900,4,0,'tire',0),(5,900,4,1,'tire',0);
            """)
            old, new = Path(folder)/"old", Path(folder)/"new"
            def ad(i):
                return (f"<Ad><Id>md_{i}</Id><Price>800</Price><ProductType>Шины</ProductType>"
                        '<Brand>B</Brand><Model>M</Model><Title>T</Title><CompanyName>Store №1</CompanyName>'
                        '<Images><Image url="https://example.org/a"/></Images></Ad>')
            old.write_text(f"<Ads>{ad(1)}</Ads>", encoding="utf-8")
            for flag, ids in [(False, [1,5]), (True, [1,4,5])]:
                new.write_text("<Ads>" + "".join(map(ad, range(1,6))) + "</Ads>", encoding="utf-8")
                reconcile_tires(new, old, conn, suppliers=flag)
                self.assertEqual(ET.parse(new).getroot()[-1].findtext("CompanyName"), "Store 1")
                self.assertEqual(ET.parse(new).getroot()[0].findtext("CompanyName"), "Store №1")
                self.assertEqual([(x.findtext("Id"),x.findtext("Price")) for x in ET.parse(new).getroot()],
                                 [(f"md_{i}", "900") for i in ids])

    def test_formula(self):
        for model in ("Ice", "Ice FR", "Rosso", "Energy"):
            self.assertEqual(canonical_feed_brand_model(
                title=f"Formula {model} 205/55 R16 91H"), ("Formula", model))

    def test_guard(self):
        profile = dict(allow_pay_over_limit=False, autoload_enabled=True,
                       feeds_data=[dict(feed_url="feed")])
        with TemporaryDirectory() as directory:
            path = Path(directory) / "new.xml"
            old = Path(directory) / "old.xml"
            ad = "<Ad><Id>md_1</Id><ListingFee>Package</ListingFee></Ad>"
            old.write_text(f"<Ads>{ad}</Ads>")
            path.write_bytes(old.read_bytes())
            check_package_feed(profile, "feed", path, old)
            for flag in (True, None):
                with self.assertRaises(RuntimeError):
                    check_package_feed(dict(profile, allow_pay_over_limit=flag), "feed", path)
            for bad in (ad + ad, ad.replace("Package", "Single"), ad.replace("md_1", "md_2")):
                path.write_text(f"<Ads>{bad}</Ads>")
                with self.assertRaises(RuntimeError):
                    check_package_feed(profile, "feed", path, old)
