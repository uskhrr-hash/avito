"""CLI: python -m avito_chat_sandbox"""

from __future__ import annotations

import sys

from .bot import BotCore
from . import llm


def main() -> int:
    llm.load_env()
    try:
        llm._require_api_key()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    bot = BotCore()
    history: list[dict[str, str]] = []
    print("Avito chat sandbox. /quit — выход, /clear — сброс истории.")
    print("Компания: Шинный Центр №1 (shinaufa), Уфа.\n")

    while True:
        try:
            line = input("Вы> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line in ("/quit", "/exit", "/q"):
            break
        if line == "/clear":
            history.clear()
            bot.reset_session_note()
            print("(история очищена)\n")
            continue
        try:
            resp = bot.reply(line, history=history)
        except RuntimeError as exc:
            print(f"Ошибка: {exc}", file=sys.stderr)
            return 1
        history.append({"role": "user", "content": line})
        history.append({"role": "assistant", "content": resp.reply})
        flag = "да" if resp.escalate else "нет"
        print(f"Бот> {resp.reply}")
        print(f"  [escalate={flag}] {resp.reason}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
