"""Cliente mínimo de la API oficial de WhatsApp (Meta Cloud API)."""
from __future__ import annotations

import logging
import os

import requests

log = logging.getLogger(__name__)


class WhatsAppError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(f"WhatsApp API error {code}: {message}")
        self.code = code


class WhatsApp:
    def __init__(self, token=None, phone_number_id=None, version=None, dry=False):
        self.token = token or os.getenv("WA_TOKEN", "")
        self.phone_number_id = phone_number_id or os.getenv("WA_PHONE_NUMBER_ID", "")
        self.version = version or os.getenv("GRAPH_VERSION") or "v23.0"
        self.dry = dry
        self.outbox: list[dict] = []  # en modo prueba se guardan acá en vez de enviarse

    def _post(self, to: str, payload: dict) -> dict:
        body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **payload}
        if self.dry:
            self.outbox.append(body)
            return {}
        r = requests.post(
            f"https://graph.facebook.com/{self.version}/{self.phone_number_id}/messages",
            headers={"Authorization": f"Bearer {self.token}"}, json=body, timeout=30)
        if r.status_code < 400:
            return r.json()
        err = (r.json() if r.headers.get("content-type", "").startswith("application/json") else {}).get("error", {})
        code = err.get("code")
        # Números argentinos: WhatsApp los informa como 549..., pero la lista de destinatarios
        # de prueba a veces los guarda sin el 9. Si rebota por eso, se reintenta sin el 9.
        if code == 131030 and to.startswith("549"):
            log.info("Reintentando sin el 9 de celular argentino")
            return self._post("54" + to[3:], payload)
        raise WhatsAppError(code, err.get("message") or r.text[:300])

    def text(self, to: str, body: str) -> dict:
        return self._post(to, {"type": "text", "text": {"body": body[:4096], "preview_url": False}})

    def buttons(self, to: str, body: str, buttons: list[tuple[str, str]]) -> dict:
        """Hasta 3 botones. Título de cada botón: máx. 20 caracteres."""
        return self._post(to, {"type": "interactive", "interactive": {
            "type": "button", "body": {"text": body[:1024]},
            "action": {"buttons": [{"type": "reply", "reply": {"id": i, "title": t[:20]}}
                                   for i, t in buttons[:3]]}}})

    def list(self, to: str, body: str, button: str, rows: list[tuple[str, str, str]]) -> dict:
        """Menú desplegable de hasta 10 opciones: (id, título ≤24, descripción ≤72)."""
        return self._post(to, {"type": "interactive", "interactive": {
            "type": "list", "body": {"text": body[:4096]},
            "action": {"button": button[:20], "sections": [{"title": "Opciones", "rows": [
                {"id": i, "title": t[:24], "description": d[:72]} for i, t, d in rows[:10]]}]}}})

    def template(self, to: str, name: str, lang: str, params: list[str]) -> dict:
        return self._post(to, {"type": "template", "template": {
            "name": name, "language": {"code": lang},
            "components": [{"type": "body", "parameters": [
                {"type": "text", "text": p[:1000]} for p in params]}]}})
