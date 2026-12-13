# -*- coding: utf-8 -*-
from avito_chat_sandbox.bot import BotCore
import json

bot = BotCore()
r1 = bot.reply("пирелли на 15 есть")
print("1", r1.escalate, r1.reply)
hist = [
    {"role": "user", "content": "пирелли на 15 есть"},
    {"role": "assistant", "content": r1.reply},
]
r2 = bot.reply("лето 195/65", history=hist)
print("2", json.dumps({"reply": r2.reply, "escalate": r2.escalate, "reason": r2.reason}, ensure_ascii=False))
r3 = bot.reply("зима 195/65 R15", history=hist)
print("3", json.dumps({"reply": r3.reply, "escalate": r3.escalate, "reason": r3.reason}, ensure_ascii=False))
