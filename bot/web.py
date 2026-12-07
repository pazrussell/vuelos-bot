"""Servidor que recibe los mensajes de WhatsApp (webhook de Meta).

Local:      flask --app bot.web run --port 8000
Producción: gunicorn bot.web:app
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os

from flask import Flask, abort, request

from .conversation import Bot
from .db import DB
from .whatsapp import WhatsApp

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("vuelos-bot.web")


def create_app(db: DB | None = None, wa: WhatsApp | None = None) -> Flask:
    app = Flask(__name__)
    state = {}

    def bot() -> Bot:  # se crea en el primer uso, para que arranque rápido
        if "bot" not in state:
            state["bot"] = Bot(db or DB(), wa or WhatsApp())
        return state["bot"]

    allowed = {n.strip().lstrip("+") for n in os.getenv("ALLOWED_NUMBERS", "").split(",") if n.strip()}

    @app.get("/")
    def health():
        return "ok"

    @app.get("/webhook")
    def verify():
        if (request.args.get("hub.mode") == "subscribe"
                and request.args.get("hub.verify_token") == os.getenv("WA_VERIFY_TOKEN")):
            return request.args.get("hub.challenge", "")
        abort(403)

    @app.post("/webhook")
    def receive():
        secret = os.getenv("WA_APP_SECRET")
        if secret:
            expected = "sha256=" + hmac.new(secret.encode(), request.get_data(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected, request.headers.get("X-Hub-Signature-256", "")):
                abort(403)

        data = request.get_json(silent=True) or {}
        for entry in data.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                names = {c.get("wa_id"): c.get("profile", {}).get("name") for c in value.get("contacts", [])}
                for msg in value.get("messages", []):
                    try:
                        handle_message(bot(), msg, names, allowed)
                    except Exception:
                        log.exception("Error procesando mensaje %s", msg.get("id"))
        return "ok"  # siempre 200, si no Meta reintenta en loop

    return app


def handle_message(bot: Bot, msg: dict, names: dict, allowed: set[str]) -> None:
    wa_id = msg.get("from", "")
    if allowed and wa_id not in allowed:
        log.info("Mensaje de número no habilitado: %s", wa_id)
        return
    if not bot.db.mark_processed(msg.get("id", "")):
        return
    text, reply_id = "", None
    kind = msg.get("type")
    if kind == "text":
        text = msg["text"].get("body", "")
    elif kind == "interactive":
        inter = msg["interactive"]
        reply = inter.get("button_reply") or inter.get("list_reply") or {}
        reply_id, text = reply.get("id"), reply.get("title", "")
    elif kind == "button":  # botón de una plantilla
        text = msg["button"].get("text", "")
    else:
        bot.db.touch_user(wa_id, names.get(wa_id))
        bot.wa.text(wa_id, "Por ahora solo entiendo texto 🙂. Escribí *menu* para empezar.")
        return
    bot.handle(wa_id, names.get(wa_id), text, reply_id)


app = create_app()
