"""Revisión programada: busca ofertas para las alertas que tocan y avisa por WhatsApp.

Corre cada hora (GitHub Actions); cada alerta se revisa según la frecuencia que eligió la persona.
    python -m bot.checker
    python -m bot.checker --dry-run   # muestra los mensajes en pantalla, no envía ni guarda
"""
from __future__ import annotations

import argparse
import logging
import os
import time
from collections import defaultdict

import requests

from .conversation import money
from .db import DB
from .fetch import Fetcher
from .models import Deal, Watch
from .sources import SOURCES
from .whatsapp import WhatsApp, WhatsAppError

log = logging.getLogger("vuelos-bot.checker")
WINDOW = 24 * 3600 - 300  # ventana de 24 h de WhatsApp, con 5 min de margen
TEMPLATE = os.getenv("WA_TEMPLATE", "alerta_vuelo")
TEMPLATE_LANG = os.getenv("WA_TEMPLATE_LANG", "es_AR")


def to_watch(a: dict) -> Watch:
    sources = ["promociones_aereas"]
    if a["trip_type"] != "packages":
        sources += ["despegar", "turismocity"]
    return Watch(name=a["destination_name"], origin=a["origin"], destination=a["destination"],
                 origin_name=a["origin_name"], destination_name=a["destination_name"],
                 keywords=a["keywords"], max_price={a["currency"]: a["max_price"]}, sources=sources)


def wanted(alert: dict, deal: Deal) -> bool:
    if alert["trip_type"] == "flights":
        return not deal.package
    if alert["trip_type"] == "packages":
        return deal.package
    return True


_RATE: dict = {}


def usd_rate() -> float | None:
    """Cotización del dólar tarjeta (ARS por USD), para comparar topes en otra moneda.
    Se puede fijar a mano con la variable USD_ARS."""
    if "v" not in _RATE:
        rate = None
        if os.getenv("USD_ARS"):
            rate = float(os.environ["USD_ARS"])
        else:
            try:
                r = requests.get("https://dolarapi.com/v1/dolares/tarjeta", timeout=15)
                rate = float(r.json()["venta"])
            except Exception as e:
                log.warning("No pude obtener la cotización del dólar: %s", e)
        _RATE["v"] = rate
    return _RATE["v"]


def in_currency(price: int | None, currency: str | None, target: str) -> int | None:
    if price is None or currency is None:
        return None
    if currency == target:
        return price
    rate = usd_rate()
    if not rate:
        return None
    return round(price * rate) if target == "ARS" else round(price / rate)


def evaluate(db: DB, alert: dict, deal: Deal):
    """Decide si avisar. Devuelve (avisar, operación a guardar después de enviar)."""
    limit = alert["max_price"]
    converted = in_currency(deal.price, deal.currency, alert["currency"])
    under = converted is not None and converted <= limit
    prev = db.get_sent(alert["id"], deal.key)
    if deal.kind == "post":
        if prev:
            return False, None
        # publicación sin precio legible (o sin cotización): se avisa igual, coincide el destino
        ok = under or converted is None
        return ok, ("put", deal.key, deal.price, deal.currency)
    if not under:
        return False, (("drop", deal.key) if prev else None)  # volvió a subir: se resetea
    prev_price = in_currency(prev["price"], prev["currency"], alert["currency"]) if prev else None
    if prev_price is not None and converted >= prev_price:
        return False, None
    return True, ("put", deal.key, deal.price, deal.currency)


def apply(db: DB, alert_id: int, op) -> None:
    if op and op[0] == "put":
        db.put_sent(alert_id, *op[1:])
    elif op and op[0] == "drop":
        db.drop_sent(alert_id, op[1])


def detail_message(items: list[tuple[dict, Deal]]) -> str:
    lines = ["✈️ *Ofertas encontradas*", ""]
    for alert_id in dict.fromkeys(a["id"] for a, _ in items):
        group = [(a, d) for a, d in items if a["id"] == alert_id]
        a = group[0][0]
        lines.append(f"📍 *{a['origin_name']} → {a['destination_name']}* (tope {money(a['max_price'], a['currency'])})")
        for _, d in sorted(group, key=lambda x: (x[1].price is None, x[1].price or 0)):
            tag = " · paquete" if d.package else ""
            lines.append(f"• {d.price_label()} — {d.source}{tag}")
            if d.kind == "post":
                lines.append(f"  {d.title}")
            lines.append(f"  {d.url}")
        lines.append("")
    return "\n".join(lines).strip()


def notify(db: DB, wa: WhatsApp, wa_id: str, items: list[tuple[dict, Deal]], now: int) -> None:
    user = db.get_user(wa_id) or {}
    full = detail_message(items)
    if now - (user.get("last_inbound_at") or 0) < WINDOW:
        # La persona escribió en las últimas 24 h: se puede mandar el detalle completo.
        for chunk in _chunks(full):
            wa.text(wa_id, chunk)
        return
    # Fuera de la ventana de 24 h, WhatsApp solo permite plantillas aprobadas.
    alert, best = min(items, key=lambda x: (x[1].price is None, x[1].price or 0))
    others = len(items) - 1
    extra = f" (y {others} oferta{'s' if others > 1 else ''} más)" if others else ""
    wa.template(wa_id, TEMPLATE, TEMPLATE_LANG,
                [alert["destination_name"], best.price_label() + extra, best.source, best.url])
    db.set_pending(wa_id, full)


def _chunks(text: str, size: int = 3500) -> list[str]:
    parts, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > size and cur:
            parts.append(cur)
            cur = ""
        cur += line + "\n"
    return parts + [cur] if cur.strip() else parts


def run(db: DB, wa: WhatsApp, fetcher=None, now: int | None = None, dry_run: bool = False) -> int:
    now = now or int(time.time())
    fetcher = fetcher or Fetcher()
    due = db.due_alerts(now)
    log.info("%d alerta(s) para revisar", len(due))
    found: dict[str, list] = defaultdict(list)
    try:
        for alert in due:
            watch = to_watch(alert)
            for source in watch.sources:
                try:
                    deals = SOURCES[source](watch, fetcher)
                except Exception as e:  # una fuente caída no frena a las demás
                    log.warning("[%s] %s falló: %s", watch.name, source, e)
                    continue
                for d in deals:
                    if not wanted(alert, d):
                        continue
                    send, op = evaluate(db, alert, d)
                    log.info("[#%s %s] %s %s %s", alert["id"], source, d.price_label(),
                             "→ AVISAR" if send else "", d.title[:50])
                    if send:
                        found[alert["wa_id"]].append((alert, d, op))
                    elif op and not dry_run:
                        apply(db, alert["id"], op)
            if not dry_run:
                db.mark_checked(alert["id"], now)
    finally:
        if hasattr(fetcher, "close"):
            fetcher.close()

    sent = 0
    for wa_id, items in found.items():
        try:
            notify(db, wa, wa_id, [(a, d) for a, d, _ in items], now)
        except WhatsAppError as e:
            log.error("No se pudo avisar a %s: %s", wa_id, e)
            continue  # no se marca como enviado: se reintenta en la próxima corrida
        if not dry_run:
            for a, _, op in items:
                apply(db, a["id"], op)
        sent += len(items)
    log.info("Avisos enviados: %d", sent)
    return sent


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    wa = WhatsApp(dry=args.dry_run)
    run(DB(), wa, dry_run=args.dry_run)
    for m in wa.outbox:
        print(m)


if __name__ == "__main__":
    main()
