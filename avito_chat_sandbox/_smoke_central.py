#!/usr/bin/env python3
from pathlib import Path
import yaml
import psycopg2
import sys

sys.path.insert(0, "/opt/avito_tires_parser")
from avito_chat_sandbox.stock_lookup import build_stock_fact
from avito_chat_sandbox import erp_register

print("meta", erp_register.resolve_warehouse_meta("УШК Центральный склад"))

d = yaml.safe_load(Path("/opt/avito_tires_parser/secrets.local.yaml").read_text())["db"]
conn = psycopg2.connect(
    host=d["host"], port=d["port"], dbname=d["database"], user=d["user"], password=d["password"]
)
cur = conn.cursor()
cur.execute(
    """
    select cast(r.product_id as text), r.quantity
    from logistics.register r
    join logistics.suppliers s on r.supplier_id = s.id
    join products p on r.product_id = p.id
    join products m on p.parent_id = m.id
    join products b on m.parent_id = b.id
    where b.parent_id = 1 and m.params->>'type' in ('2', '3')
      and s.name = %s and coalesce(r.quantity, 0) > 0
    limit 5
    """,
    ("УШК Центральный склад",),
)
arts = [r[0] for r in cur.fetchall()]
conn.close()
print("arts", arts)
for raw in arts[:2]:
    art = str(raw).strip()
    if art.endswith(".0"):
        art = str(int(float(art)))
    f = build_stock_fact(art)
    print("---", f.article)
    print(f.card_text)
    print()
