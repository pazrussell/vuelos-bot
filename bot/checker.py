"""Revisión de alertas: busca precios y le escribe a la persona en CADA revisión.

- Si algo entra en el presupuesto total → mensaje 🎉 con las opciones.
- Si no → resumen 🔎 con lo más barato que encontró.

Lo lanza el servidor (bot/web.py, /cron) cuando alguna alerta está por vencer su frecuencia,
o GitHub Actions como respaldo.
    python -m bot.checker
    python -m bot.checker --dry-run   # muestra los mensajes en pantalla, no envía ni guarda
"""
from __future__ import annotations

import argparse
import logging
import os
import time
from datetime import date, timedelta

import requests

from . import posts as feeds
from .conversation import FREQUENCIES, money, people_label, trip_label
from .dates import departure_samples
from .db import DB
from .fetch import Fetcher
from .search import ENGINES, LUGGAGE, Query, Quote
from .whatsapp import WhatsApp, WhatsAppError

log = logging.getLogger("vuelos-bot.checker")
WINDOW = 24 * 3600 - 300  # ventana de 24 h de WhatsApp, con 5 min de margen
DATES_PER_CHECK = int(os.getenv("DATES_PER_CHECK", "2"))
TEMPLATE_DEAL = os.getenv("WA_TEMPLATE", "alerta_vuelo")
TEMPLATE_SUMMARY = os.getenv("WA_TEMPLATE_SUMMARY", "resumen_alerta")
TEMPLATE_LANG = os.getenv("WA_TEMPLATE_LANG", "es_AR")

# Aerolíneas Argentinas: solo se consulta si vuela esa ruta (destinos argentinos + internacionales propios)
AR_DOMESTIC = {"BUE", "COR", "ROS", "MDZ", "BRC", "SLA", "JUJ", "IGR", "USH", "FTE", "MDQ", "TUC",
               "NQN", "PMY", "REL", "UAQ", "BHI", "CRD", "CPC", "CNQ", "PSS"}
AR_INTERNATIONAL = {"MIA", "NYC", "MAD", "ROM", "SCL", "RIO", "SAO", "FLN", "SSA", "PUJ", "CUN",
                    "ASU", "MVD", "PDP", "LIM", "BOG", "HAV", "AUA", "CUR", "NAT", "MCZ", "REC"}

_RATE: dict = {}


def usd_rate() -> float | None:
    """Cotización del dólar tarjeta (ARS por USD). Se puede fijar con la variable USD_ARS."""
    if "v" not in _RATE:
        rate = None
        if os.getenv("USD_ARS"):
            rate = float(os.environ["USD_ARS"])
        else:
            try:
                rate = float(requests.get("https://dolarapi.com/v1/dolares/tarjeta", timeout=15).json()["venta"])
            except Exception as e:
                log.warning("No pude obtener la cotización del dólar: %s", e)
        _RATE["v"] = rate
    return _RATE["v"]


def convert(amount: int | None, currency: str | None, target: str) -> int | None:
    if amount is None or currency is None:
        return None
    if currency == target:
        return amount
    rate = usd_rate()
    if not rate:
        return None
    return round(amount * rate) if target == "ARS" else round(amount / rate)


# ---------- qué buscar ----------

def build_queries(a: dict, today: date) -> tuple[list[Query], int]:
    """Fechas a probar en esta revisión (rota entre revisiones para cubrir todo el rango)."""
    if a["product"] == "packages":
        return [], a.get("cursor", 0)
    start = max(date.fromisoformat(a["date_start"]), today + timedelta(days=1))
    end = date.fromisoformat(a["date_end"])
    common = dict(origin=a["origin"], destination=a["destination"], adults=a["adults"],
                  children=a["children"], direct_only=a["direct_only"], luggage=a.get("luggage") or "personal")
    roundtrip = a["trip"] == "roundtrip"
    if roundtrip and a["exact_days"] and not a.get("stay_days"):
        return [Query(depart=start, ret=end, **common)], 0  # ida y vuelta con días exactos
    stay = a.get("stay_days") if roundtrip else None
    samples = departure_samples(start, end, stay)
    cursor = a.get("cursor", 0) % len(samples)
    picked = [samples[(cursor + i) % len(samples)] for i in range(min(DATES_PER_CHECK, len(samples)))]
    queries = [Query(depart=d, ret=d + timedelta(days=stay) if stay else None, **common) for d in picked]
    return queries, (cursor + len(picked)) % len(samples)


def engines_for(a: dict) -> list[str]:
    names = ["google", "kayak"]
    route = {a["origin"], a["destination"]}
    if route <= AR_DOMESTIC or (route & AR_DOMESTIC and route & AR_INTERNATIONAL):
        names.append("aerolineas")
    return names


# ---------- mensajes ----------

MIN_OPTIONS = 3   # cada mensaje trae al menos 3 opciones (si los sitios las devolvieron)
MAX_OPTIONS = 8


def quote_line(q: Quote, target: str, luggage: str = "personal") -> str:
    conv = convert(q.total, q.currency, target)
    main = money(conv, target) if conv is not None else money(q.total, q.currency)
    extra = f" ({money(q.total, q.currency)})" if conv is not None and q.currency != target else ""
    approx = "≈ " if q.estimated or extra else ""
    dates = f"salida {q.depart:%d/%m}" + (f", vuelta {q.ret:%d/%m}" if q.ret else "") if q.depart else ""
    stops = " · directo" if q.direct else " · con escalas" if q.direct is False else ""
    bags = ""
    if luggage != "personal":
        bags = " · con equipaje incluido" if q.bags_included else " · sin equipaje"
    note = f"\n  {q.note}" if q.note else ""
    return f"{approx}{main} total{extra} — {q.source}{stops}{bags}{note}\n  {dates}\n  {q.url}"


def post_line(p, conv: int | None, target: str) -> str:
    price = f"≈ {money(conv, target)} total · " if conv else ""
    return f"{price}{p.source}{' · paquete' if p.package else ''}\n  {p.title}\n  {p.url}"


def header(a: dict) -> str:
    lug = f" · {LUGGAGE.get(a.get('luggage') or 'personal')}" if a["product"] != "packages" else ""
    return (f"📍 {a['origin_name']} → *{a['destination_name']}*\n"
            f"📅 {a['date_label']} · 👥 {people_label(a)} · {trip_label(a)}{lug}\n"
            f"💸 Tu presupuesto: {money(a['max_total'], a['currency'])} en total")


def next_check_text(a: dict) -> str:
    return next((t for m, t, _ in FREQUENCIES if m == a["frequency_minutes"]), "").lower()


def numbered(lines: list[str], start: int = 1) -> list[str]:
    return [f"{i}. {line}" for i, line in enumerate(lines, start)]


def check_alert(a: dict, fetcher: Fetcher, db: DB | None, today: date) -> dict:
    """Busca para una alerta y arma el mensaje. Devuelve
    {'deal', 'text', 'best', 'posts', 'cursor', 'post_keys', 'count'}."""
    cur = a["currency"]
    luggage = a.get("luggage") or "personal"
    queries, cursor = build_queries(a, today)
    quotes: list[Quote] = []
    for q in queries:
        for name in engines_for(a):
            try:
                res = ENGINES[name](q, fetcher) or []
                log.info("[#%s] %s %s→%s %s: %s", a["id"], name, q.origin, q.destination, q.depart,
                         ", ".join(f"{r.total} {r.currency}" for r in res) or "sin precio")
                quotes += res
            except Exception as e:
                log.warning("[#%s] %s falló: %s", a["id"], name, e)

    # Publicaciones de ofertas (blogs): todas las que coinciden; las nuevas dentro del presupuesto son "oferta"
    matching_posts = []
    for feed_name, fn in feeds.FEEDS.items():
        try:
            items = fn(fetcher)
        except Exception as e:
            log.warning("feed %s falló: %s", feed_name, e)
            continue
        for p in items:
            if not feeds.matches(p, a["keywords"], a.get("origin_keywords", [])):
                continue
            if a["product"] == "flights" and p.package or a["product"] == "packages" and not p.package:
                continue
            if db and db.was_sent(a["id"], p.url):
                continue  # ya se la mandé antes: no la repito
            total = p.price * (a["adults"] + a["children"]) if p.price else None
            matching_posts.append((p, convert(total, p.currency, cur)))
    new_posts = [(p, c) for p, c in matching_posts if c is None or c <= a["max_total"]]

    # Todas las opciones juntas, de la más barata a la más cara
    options = []  # (precio en la moneda de la alerta, entra en presupuesto, texto)
    for q in quotes:
        conv = convert(q.total, q.currency, cur)
        if conv is not None:
            options.append((conv, conv <= a["max_total"], quote_line(q, cur, luggage), q))
    for p, conv in matching_posts:
        ok = conv is None or conv <= a["max_total"]
        options.append((conv if conv is not None else 10**12, ok, post_line(p, conv, cur), p))
    options.sort(key=lambda o: o[0])
    under = [o for o in options if o[1]]
    over = [o for o in options if not o[1]]
    under_quotes = [o[3] for o in under if isinstance(o[3], Quote)]
    is_deal = bool(under_quotes or new_posts)

    lines = []
    if is_deal:
        lines += ["🎉 *¡Encontré opciones dentro de tu presupuesto!*", "", header(a), ""]
        lines += numbered([o[2] for o in under[:MAX_OPTIONS]])
        if len(under) < MIN_OPTIONS and over:
            fill = over[:MIN_OPTIONS - len(under)]
            lines += ["", "Otras opciones, un poco arriba de tu presupuesto:"]
            lines += numbered([o[2] for o in fill], len(under[:MAX_OPTIONS]) + 1)
    else:
        lines += [f"🔎 *Revisé tu alerta a {a['destination_name']}*", "", header(a), ""]
        if options:
            lines.append("Todavía nada dentro de tu presupuesto. Las opciones más baratas que vi:")
            lines += numbered([o[2] for o in options[:max(MIN_OPTIONS, 5)]])
        elif a["product"] == "packages":
            lines.append("No encontré paquetes publicados a ese destino por ahora.")
        else:
            lines.append("Esta vez los buscadores no me devolvieron precios para esas fechas.")
    shown = min(len(options), MAX_OPTIONS if is_deal else max(MIN_OPTIONS, 5))
    if 0 < len(options) < MIN_OPTIONS:
        lines.append(f"\n(Esta vez los sitios solo me dieron {len(options)} opción{'es' if len(options) > 1 else ''}.)")
    if luggage != "personal" and any(isinstance(o[3], Quote) and not o[3].bags_included for o in options[:shown]):
        lines.append("\n🧳 Las opciones marcadas *sin equipaje* muestran la tarifa básica: el carry on o la valija pueden sumar.")
    if queries:
        lines.append("\nFechas de salida revisadas: " + ", ".join(f"{q.depart:%d/%m}" for q in queries) + ".")
    if is_deal:
        lines.append("Confirmá precio, fechas y equipaje en el sitio antes de comprar.")
    lines.append(f"Sigo buscando y te vuelvo a escribir {next_check_text(a)}.")

    best_quote = min(under_quotes, key=lambda q: convert(q.total, q.currency, cur)) if under_quotes else None
    priced = [(o[0], o[3]) for o in options if isinstance(o[3], Quote)]
    return {"deal": is_deal, "text": "\n".join(lines), "cursor": cursor, "count": len(options),
            "best": best_quote if is_deal else (priced[0] if priced else None),
            "posts": new_posts, "post_keys": [p.url for p, _ in new_posts]}


def notify(db: DB, wa: WhatsApp, a: dict, result: dict, now: int) -> None:
    user = db.get_user(a["wa_id"]) or {}
    if now - (user.get("last_inbound_at") or 0) < WINDOW:
        wa.text(a["wa_id"], result["text"][:4000])
        return
    # Fuera de la ventana de 24 h, WhatsApp solo deja mandar plantillas aprobadas.
    cur = a["currency"]
    if result["deal"]:
        best = result["best"]
        if best:
            conv = convert(best.total, best.currency, cur)
            price, source, url = f"{money(conv or best.total, cur if conv else best.currency)} en total", best.source, best.url
        else:
            p, conv = result["posts"][0]
            price = f"{money(conv, cur)} en total" if conv else "una oferta publicada"
            source, url = p.source, p.url
        wa.template(a["wa_id"], TEMPLATE_DEAL, TEMPLATE_LANG, [a["destination_name"], price, source, url])
    else:
        if result["best"]:
            v, q = result["best"]
            line = f"lo más barato que vi es {money(v, cur)} en total en {q.source}, y tu presupuesto es {money(a['max_total'], cur)}"
        else:
            line = "todavía no encontré precios dentro de tus fechas"
        wa.template(a["wa_id"], TEMPLATE_SUMMARY, TEMPLATE_LANG, [a["destination_name"], line])
    db.set_pending(a["wa_id"], result["text"])


def expire(db: DB, wa: WhatsApp, a: dict, now: int, dry_run: bool) -> None:
    text = (f"⌛ Tu alerta a *{a['destination_name']}* ({a['date_label']}) terminó porque ya pasaron esas fechas. "
            "La pausé. Escribí *menu* para crear una nueva.")
    if not dry_run:
        db.set_active(a["id"], False)
    try:
        user = db.get_user(a["wa_id"]) or {}
        if now - (user.get("last_inbound_at") or 0) < WINDOW:
            wa.text(a["wa_id"], text)
    except WhatsAppError as e:
        log.warning("No pude avisar vencimiento: %s", e)


def run(db: DB, wa: WhatsApp, fetcher=None, now: int | None = None, today: date | None = None,
        dry_run: bool = False) -> int:
    now = now or int(time.time())
    today = today or date.today()
    fetcher = fetcher or Fetcher()
    due = db.due_alerts(now)
    log.info("%d alerta(s) para revisar", len(due))
    sent = 0
    try:
        for a in due:
            if date.fromisoformat(a["date_end"]) < today + timedelta(days=1):
                expire(db, wa, a, now, dry_run)
                continue
            result = check_alert(a, fetcher, db, today)
            try:
                notify(db, wa, a, result, now)
                sent += 1
            except WhatsAppError as e:
                log.error("No se pudo avisar a %s: %s", a["wa_id"], e)
            if not dry_run:
                for k in result["post_keys"]:
                    db.mark_sent(a["id"], k)
                db.mark_checked(a["id"], now, result["cursor"])
    finally:
        if hasattr(fetcher, "close"):
            fetcher.close()
    log.info("Mensajes enviados: %d", sent)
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
