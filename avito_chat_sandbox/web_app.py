"""Минимальный Flask-чат для песочницы. Порт 5055 или AVITO_CHAT_PORT.

Каналы:
  /chat/       — Avito (снимок склада)
  /chat-site/  — каталог сайта shinaufa.ru (Postgres)
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Optional

# Allow `python web_app.py` from package dir
_ROOT = Path(__file__).resolve().parent
_LAB = _ROOT.parent
if str(_LAB) not in sys.path:
    sys.path.insert(0, str(_LAB))

from flask import Flask, jsonify, render_template, request

from avito_chat_sandbox import llm
from avito_chat_sandbox import site_catalog
from avito_chat_sandbox.bot import BotCore, response_to_dict

llm.load_env()

app = Flask(
    __name__,
    template_folder=str(_ROOT / "templates"),
)
_bot = BotCore()


def _merge_listing_context(
    listing: Any,
    article: Optional[str],
) -> Optional[str]:
    art = (article or "").strip() if isinstance(article, str) else ""
    if isinstance(listing, dict):
        data = dict(listing)
        if art and not data.get("article"):
            data["article"] = art
        return json.dumps(data, ensure_ascii=False)
    if isinstance(listing, str) and listing.strip():
        text = listing.strip()
        if art and "article" not in text.lower() and "артикул" not in text.lower():
            return f"article={art}\n{text}"
        return text
    if art:
        return f"article={art}"
    return None


def _parse_channel_town(data: dict) -> tuple[str, str]:
    channel = (data.get("channel") or request.args.get("channel") or "avito").strip().lower()
    if channel not in ("avito", "site"):
        channel = "avito"
    town_raw = data.get("town") or request.args.get("town") or site_catalog.DEFAULT_TOWN
    town = site_catalog.normalize_town(str(town_raw))
    return channel, town


@app.get("/")
def index():
    return render_template("chat.html")


@app.get("/chat-site/")
@app.get("/chat-site")
def chat_site():
    return render_template("chat_site.html")


@app.post("/api/chat")
@app.post("/chat-site/api/chat")
def api_chat():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    if not message:
        return jsonify({"ok": False, "error": "Пустое сообщение"}), 400
    history = data.get("history")
    if history is not None and not isinstance(history, list):
        return jsonify({"ok": False, "error": "history должен быть списком"}), 400
    listing = data.get("listing_context")
    article = data.get("article")
    if article is not None and not isinstance(article, str):
        article = str(article)
    listing_merged = _merge_listing_context(listing, article)
    channel, town = _parse_channel_town(data)
    # /chat-site/ UI always uses site channel unless explicitly overridden
    if request.path.startswith("/chat-site/") and "channel" not in data:
        channel = "site"
    try:
        resp = _bot.reply(
            message,
            history=history,
            listing_context=listing_merged,
            article=article if isinstance(article, str) else None,
            channel=channel,
            town=town,
        )
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 503
    out = response_to_dict(resp)
    out["ok"] = True
    out["channel"] = channel
    if channel == "site":
        out["town"] = town
    return jsonify(out)


@app.get("/ping")
def ping():
    dsn_ok = bool(site_catalog.dsn_from_env())
    return jsonify(
        {
            "ok": True,
            "service": "avito_chat_sandbox",
            "site_dsn_configured": dsn_ok,
        }
    )


def main() -> None:
    port = int(os.environ.get("AVITO_CHAT_PORT") or os.environ.get("PORT") or "5055")
    debug = os.environ.get("FLASK_DEBUG", "1").strip().lower() in ("1", "true", "yes")
    # Bind all interfaces on VPS behind nginx; local default still fine via 0.0.0.0
    host = (os.environ.get("AVITO_CHAT_HOST") or "127.0.0.1").strip() or "127.0.0.1"
    app.run(host=host, port=port, debug=debug)


if __name__ == "__main__":
    main()
