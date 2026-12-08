"""Servidor que recibe los mensajes de WhatsApp (webhook de Meta).

Local:      flask --app bot.web run --port 8000
Producción: gunicorn bot.web:app
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time

import requests
from flask import Flask, abort, jsonify, request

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
            the_db = db or DB()
            state["bot"] = Bot(the_db, wa or WhatsApp(),
                               search_now=lambda: dispatch_if_due(the_db, force=True).get("dispatched"))
        return state["bot"]

    allowed = {n.strip().lstrip("+") for n in os.getenv("ALLOWED_NUMBERS", "").split(",") if n.strip()}

    @app.get("/")
    def health():
        return "ok"

    @app.get("/cron")
    def cron():
        """Lo visita cron-job.org cada 5 minutos. Mantiene despierto el servidor y,
        si alguna alerta tiene que revisarse, lanza la búsqueda en GitHub Actions."""
        key = os.getenv("CRON_KEY")
        if not key or not hmac.compare_digest(request.args.get("key", ""), key):
            abort(403)
        return jsonify(dispatch_if_due(bot().db))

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


DISPATCH_GAP = 9 * 60  # no lanzar dos búsquedas seguidas mientras una sigue corriendo


def dispatch_if_due(db: DB, now: int | None = None, post=requests.post, force: bool = False) -> dict:
    """force=True: búsqueda pedida por la persona (alerta nueva o "Buscar ahora"). No espera el
    intervalo entre búsquedas; si ya hay una corriendo, GitHub la deja en cola para justo después."""
    now = now or int(time.time())
    due = db.due_alerts(now + 120)  # 2 min de anticipación: GitHub tarda en arrancar
    last = int(db.get_meta("last_dispatch") or 0)
    if not due:
        return {"due": 0, "dispatched": False}
    if not force and now - last < DISPATCH_GAP:
        return {"due": len(due), "dispatched": False, "reason": "busqueda en curso"}
    repo = os.getenv("GH_REPO", "")
    token = os.getenv("GH_DISPATCH_TOKEN", "")
    if not repo or not token:
        log.error("Faltan GH_REPO o GH_DISPATCH_TOKEN para lanzar la búsqueda")
        return {"due": len(due), "dispatched": False, "reason": "falta configurar GitHub"}
    r = post(f"https://api.github.com/repos/{repo}/actions/workflows/vuelos.yml/dispatches",
             headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                      "X-GitHub-Api-Version": "2022-11-28"},
             json={"ref": "main"}, timeout=20)
    ok = r.status_code == 204
    if ok:
        db.set_meta("last_dispatch", str(now))
    else:
        log.error("GitHub rechazó el lanzamiento: %s %s", r.status_code, r.text[:200])
    return {"due": len(due), "dispatched": ok, "status": r.status_code}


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
