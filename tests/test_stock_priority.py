import unittest

from avito.stock_priority import (
    ERP_PRIORITY,
    RegisterLine,
    StockPriorityConfig,
    article_has_sam_mb_cash_stock,
    is_seller_star_source,
    resolve_register_article,
    resolve_register_stock,
)


class TestStockPriority(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = StockPriorityConfig()

    def test_seller_star_source(self):
        self.assertTrue(is_seller_star_source("google"))
        self.assertTrue(is_seller_star_source("p1"))
        self.assertTrue(is_seller_star_source("db:erp"))
        self.assertFalse(is_seller_star_source("db:p5"))
        self.assertFalse(is_seller_star_source("db:p6"))

    def test_cheapest_allowed_supplier_raw_price(self):
        lines = [
            RegisterLine("100", "Tire A", "Сам МБ Уфа", 3000, 6),
            RegisterLine("100", "Tire A", "Бринэкс", 2800, 12),
        ]
        result = resolve_register_article("100", "Tire A", lines, self.cfg)
        assert result is not None
        self.assertEqual(result.priority, ERP_PRIORITY)
        self.assertEqual(result.base_price, 2800.0)
        self.assertEqual(result.supplier, "Бринэкс")

    def test_no_sam_mb_discount_multiplier(self):
        lines = [RegisterLine("100", "Tire A", "Сам МБ Уфа", 3000, 6)]
        result = resolve_register_article("100", "Tire A", lines, self.cfg)
        assert result is not None
        self.assertEqual(result.base_price, 3000.0)

    def test_moscow_ignored(self):
        lines = [
            RegisterLine("100", "Tire A", "Сам МБ Москва", 1000, 100),
            RegisterLine("100", "Tire A", "Бринэкс", 2800, 8),
        ]
        result = resolve_register_article("100", "Tire A", lines, self.cfg)
        assert result is not None
        self.assertEqual(result.supplier, "Бринэкс")

    def test_moscow_only_returns_none(self):
        lines = [RegisterLine("100", "Tire A", "Сам МБ Москва", 1000, 100)]
        self.assertIsNone(resolve_register_article("100", "Tire A", lines, self.cfg))

    def test_disallowed_suppliers_ignored(self):
        lines = [
            RegisterLine("100", "Tire A", "Шинсервис", 1000, 20),
            RegisterLine("100", "Tire A", "Римэкс", 1100, 20),
        ]
        self.assertIsNone(resolve_register_article("100", "Tire A", lines, self.cfg))

    def test_power_ufa_only_other_power_ignored(self):
        lines = [
            RegisterLine("100", "Tire A", "Пауэр Москва", 2000, 12),
            RegisterLine("100", "Tire A", "Пауэр Екб", 1900, 12),
        ]
        self.assertIsNone(resolve_register_article("100", "Tire A", lines, self.cfg))

        lines_ok = [RegisterLine("100", "Tire A", "Пауэр Уфа", 2100, 12)]
        result = resolve_register_article("100", "Tire A", lines_ok, self.cfg)
        assert result is not None
        self.assertEqual(result.supplier, "Пауэр Уфа")

    def test_excluded_suppliers_ignored(self):
        lines = [
            RegisterLine("100", "Tire A", "Колобокс Уфа", 1000, 20),
            RegisterLine("100", "Tire A", "Вектра Уфа", 1100, 20),
        ]
        self.assertIsNone(resolve_register_article("100", "Tire A", lines, self.cfg))

    def test_min_quantity_four(self):
        lines = [RegisterLine("100", "Tire A", "Бринэкс", 2800, 3)]
        self.assertIsNone(resolve_register_article("100", "Tire A", lines, self.cfg))

    def test_resolve_register_stock_groups_articles(self):
        lines = [
            RegisterLine("100", "Tire A", "Сам МБ Уфа", 3000, 6),
            RegisterLine("200", "Tire B", "Бринэкс", 2500, 8),
        ]
        out = resolve_register_stock(lines, self.cfg)
        self.assertEqual(len(out), 2)
        self.assertEqual({row.article for row in out}, {"100", "200"})

    def test_ushk_in_stock_flag_when_not_selected_supplier(self):
        lines = [
            RegisterLine("100", "Tire A", "УШК Менделеева", 3100, 8),
            RegisterLine("100", "Tire A", "Бринэкс", 2500, 12),
        ]
        result = resolve_register_article("100", "Tire A", lines, self.cfg)
        assert result is not None
        self.assertTrue(result.ushk_in_stock)
        self.assertEqual(result.supplier, "Бринэкс")

    def test_ushk_in_stock_false_without_ushk(self):
        lines = [RegisterLine("100", "Tire A", "Бринэкс", 2500, 12)]
        result = resolve_register_article("100", "Tire A", lines, self.cfg)
        assert result is not None
        self.assertFalse(result.ushk_in_stock)

    def test_sam_mb_cash_price_only_when_ufa_wins(self):
        lines = [RegisterLine("100", "Tire A", "Сам МБ Уфа", 3000, 4)]
        result = resolve_register_article("100", "Tire A", lines, self.cfg)
        assert result is not None
        self.assertTrue(result.sam_mb_cash_price)

    def test_sam_mb_cash_price_false_when_brinex_cheaper(self):
        lines = [
            RegisterLine("100", "Tire A", "Сам МБ Уфа", 3000, 10),
            RegisterLine("100", "Tire A", "Бринэкс", 2500, 50),
        ]
        result = resolve_register_article("100", "Tire A", lines, self.cfg)
        assert result is not None
        self.assertFalse(result.sam_mb_cash_price)

    def test_sam_mb_cash_stock_flag_ufa_only(self):
        lines = [RegisterLine("100", "Tire A", "Сам МБ Уфа", 3000, 4)]
        self.assertTrue(article_has_sam_mb_cash_stock("100", lines, self.cfg))

    def test_sam_mb_cash_stock_moscow_ignored(self):
        lines = [RegisterLine("100", "Tire A", "Сам МБ Москва", 3200, 100)]
        self.assertFalse(article_has_sam_mb_cash_stock("100", lines, self.cfg))


if __name__ == "__main__":
    unittest.main()