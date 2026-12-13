#!/usr/bin/env python3
import sys
sys.path.insert(0, "/opt/avito_tires_parser")
from avito_chat_sandbox import erp_register as e
from avito_chat_sandbox.stock_lookup import build_stock_fact

for name in (
    "УШК Водолаженко",
    "УШК Раевский тракт",
    "УШК Интернациональная",
    "УШК Мебельщиков",
    "УШК Центральный склад",
):
    print(name, "→", e.resolve_warehouse_meta(name))

f = build_stock_fact("17208")
print("--- 17208 ---")
print(f.card_text)
