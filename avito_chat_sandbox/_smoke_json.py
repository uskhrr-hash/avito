#!/usr/bin/env python3
import sys
sys.path.insert(0, "/opt/avito_tires_parser")
from avito_chat_sandbox.bot import BotCore, parse_bot_json

# parser unit tests
samples = [
    '{"reply":"Цена — 6990 ₽.","escalate":false,"reason":"ok"}',
    'Вот ответ:\n```json\n{"reply":"Год уточним на складе.","escalate":false,"reason":"в наличии"}\n```',
    '{"reply": "Цена 6990", "escalate": false,}',  # trailing comma
    'Просто текст без JSON про год выпуска',
    '',
]
for s in samples:
    r = parse_bot_json(s)
    print("OK" if not (r.escalate and "не удалось" in r.reason) else "FAIL", "|", r.reason[:40], "|", r.reply[:50])

bot = BotCore()
hist = [
    {"role": "user", "content": "артикул 149898 еще не продали?"},
    {"role": "assistant", "content": "Да, в наличии. Уфа, Интернациональная."},
]
for q in ("сколько говоришь стоит?", "какого она года?"):
    r = bot.reply(q, history=hist, article="149898")
    print("---", q)
    print("article", r.article, "esc", r.escalate, r.reason)
    print(r.reply)
    if r.raw:
        print("RAW:", r.raw[:300])
