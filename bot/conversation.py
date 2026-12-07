"""La charla con el bot: menú, alta de alertas paso a paso y administración."""
from __future__ import annotations

import re

from .db import MAX_ALERTS, DB
from .destinations import display, lookup
from .prices import find_prices, normalize
from .whatsapp import WhatsApp

ORIGINS = [("BUE", "Buenos Aires"), ("COR", "Córdoba"), ("ROS", "Rosario"),
           ("MDZ", "Mendoza"), ("TUC", "Tucumán")]
TRIP_TYPES = {"flights": "Solo vuelos", "both": "Vuelos y paquetes", "packages": "Solo paquetes"}
FREQUENCIES = [(3, "Cada 3 horas", "Lo más rápido posible"),
               (6, "Cada 6 horas", "4 veces por día"),
               (12, "Cada 12 horas", "A la mañana y a la noche"),
               (24, "Una vez por día", "Un resumen diario")]
MENU_WORDS = {"hola", "menu", "menú", "inicio", "buenas", "hi", "start", "empezar", "volver"}
CANCEL_WORDS = {"cancelar", "salir", "basta", "chau"}


def money(amount: int, currency: str) -> str:
    symbol = "US$" if currency == "USD" else "$"
    return f"{symbol} {amount:,}".replace(",", ".")


def parse_budget(text: str) -> tuple[str, int] | None:
    """'700', 'usd 700', '700 dólares', '$900.000', '900 mil pesos' → (moneda, monto)."""
    found = find_prices(text)
    norm = normalize(text)
    if found and found[0][0] == "USD":
        return found[0]
    m = re.search(r"\d[\d.]*", norm)
    if not m:
        return None
    amount = int(m.group().replace(".", "").rstrip(".") or 0)
    if re.search(r"\bmil\b|\bk\b", norm):
        amount *= 1000
    if amount <= 0:
        return None
    if any(w in norm for w in ("dolar", "usd", "u$s", "u$d", "us$", "verdes")):
        return "USD", amount
    if any(w in norm for w in ("peso", "ars")) or "$" in text:
        return "ARS", amount
    return ("USD", amount) if amount < 10000 else ("ARS", amount)


class Bot:
    def __init__(self, db: DB, wa: WhatsApp):
        self.db, self.wa = db, wa

    # ---------- entrada ----------
    def handle(self, wa_id: str, name: str | None, text: str = "", reply_id: str | None = None) -> None:
        user = self.db.touch_user(wa_id, name)
        word = normalize(text).strip(" .!?¿¡")

        if reply_id == "menu" or word in MENU_WORDS:
            return self.menu(wa_id, greet=word in MENU_WORDS and not reply_id, name=user["name"])
        if word in CANCEL_WORDS or reply_id == "cancel":
            self.wa.text(wa_id, "Listo, lo dejamos ahí. 👌")
            return self.menu(wa_id)
        if word == "ver":
            pending = self.db.pop_pending(wa_id)
            if pending:
                return self.wa.text(wa_id, pending)
        if reply_id == "new":
            return self.start_new(wa_id)
        if reply_id == "list" or word in {"alertas", "mis alertas"}:
            return self.show_alerts(wa_id)
        if reply_id == "help" or word in {"ayuda", "help"}:
            return self.help(wa_id)

        handler = getattr(self, f"on_{user['state']}", None)
        if handler:
            return handler(wa_id, user["draft"], text, reply_id)
        return self.menu(wa_id)

    # ---------- menú ----------
    def menu(self, wa_id: str, greet: bool = False, name: str | None = None) -> None:
        self.db.set_state(wa_id, "menu", {})
        first = (name or "").split(" ")[0]
        hello = f"¡Hola{', ' + first if first else ''}! 👋 Soy tu bot de vuelos baratos.\n\n" if greet else ""
        self.wa.buttons(wa_id, hello + "¿Qué querés hacer?",
                        [("new", "✈️ Nueva alerta"), ("list", "📋 Mis alertas"), ("help", "❓ Ayuda")])

    def on_menu(self, wa_id, draft, text, reply_id):
        self.menu(wa_id, greet=True, name=(self.db.get_user(wa_id) or {}).get("name"))

    def help(self, wa_id: str) -> None:
        self.wa.text(wa_id, (
            "Así funciono:\n\n"
            "1. Creás una alerta con destino, precio máximo y cada cuánto querés que revise.\n"
            "2. Busco en Promociones Aéreas, Despegar y Turismocity.\n"
            "3. Si aparece algo por debajo de tu precio, te escribo acá.\n\n"
            "No te repito la misma oferta: solo te vuelvo a avisar si el precio baja más.\n\n"
            "Podés escribir *menu* en cualquier momento para volver, o *cancelar* para salir."))
        self.menu(wa_id)

    # ---------- alta de alerta ----------
    def start_new(self, wa_id: str) -> None:
        if len(self.db.list_alerts(wa_id)) >= MAX_ALERTS:
            self.wa.text(wa_id, f"Ya tenés {MAX_ALERTS} alertas, que es el máximo. Borrá alguna desde 📋 Mis alertas.")
            return self.menu(wa_id)
        self.db.set_state(wa_id, "ask_dest", {})
        self.wa.text(wa_id, "¿A dónde querés viajar? 🌎\n\nEscribí la ciudad, por ejemplo: *Madrid*, *Floripa*, *Bariloche* o *Miami*.")

    def on_ask_dest(self, wa_id, draft, text, reply_id):
        place = lookup(text)
        if not place:
            return self.wa.text(wa_id, (
                "No encontré ese destino 🤔. Probá con otro nombre de la ciudad o "
                "con el código del aeropuerto de 3 letras (por ejemplo *MAD* para Madrid)."))
        draft = {"destination": place.code, "destination_name": display(place), "keywords": place.keywords}
        self.db.set_state(wa_id, "ask_origin", draft)
        self.wa.list(wa_id, f"Perfecto, *{display(place)}* ✅\n\n¿Desde qué ciudad salís?", "Elegir ciudad",
                     [(f"orig:{c}", n, "") for c, n in ORIGINS] + [("orig:other", "Otra ciudad", "La escribo yo")])

    def on_ask_origin(self, wa_id, draft, text, reply_id):
        if reply_id == "orig:other":
            self.db.set_state(wa_id, "ask_origin_text", draft)
            return self.wa.text(wa_id, "Escribime desde qué ciudad salís.")
        code = (reply_id or "").removeprefix("orig:")
        names = dict(ORIGINS)
        if code in names:
            return self._set_origin(wa_id, draft, code, names[code])
        place = lookup(text) if text else None
        if place:
            return self._set_origin(wa_id, draft, place.code, display(place))
        self.wa.text(wa_id, "Elegí una ciudad de la lista o escribí el nombre. 🙂")

    def on_ask_origin_text(self, wa_id, draft, text, reply_id):
        place = lookup(text)
        if not place:
            return self.wa.text(wa_id, "No reconocí esa ciudad. Probá de nuevo o con el código de aeropuerto.")
        self._set_origin(wa_id, draft, place.code, display(place))

    def _set_origin(self, wa_id, draft, code, name):
        if code == draft["destination"]:
            return self.wa.text(wa_id, "El origen no puede ser igual al destino 😅. Elegí otra ciudad.")
        draft.update(origin=code, origin_name=name)
        self.db.set_state(wa_id, "ask_price", draft)
        self.wa.text(wa_id, (
            "¿Cuánto querés pagar como máximo por persona? 💸\n\n"
            "Ejemplos: *700 dólares*, *USD 1200* o *$900.000*."))

    def on_ask_price(self, wa_id, draft, text, reply_id):
        budget = parse_budget(text)
        if not budget:
            return self.wa.text(wa_id, "No entendí el monto. Escribilo así: *700 dólares* o *$900.000*.")
        draft.update(currency=budget[0], max_price=budget[1])
        self.db.set_state(wa_id, "ask_type", draft)
        self.wa.buttons(wa_id, f"Tope: *{money(budget[1], budget[0])}* ✅\n\n¿Qué estás buscando?",
                        [(f"type:{k}", v) for k, v in TRIP_TYPES.items()])

    def on_ask_type(self, wa_id, draft, text, reply_id):
        kind = (reply_id or "").removeprefix("type:")
        if kind not in TRIP_TYPES:
            word = normalize(text)
            kind = "packages" if "solo paquete" in word else "both" if "paquete" in word else "flights" if "vuelo" in word else ""
        if not kind:
            return self.wa.text(wa_id, "Elegí una de las opciones con los botones. 👆")
        draft["trip_type"] = kind
        self.db.set_state(wa_id, "ask_freq", draft)
        self.wa.list(wa_id, "¿Cada cuánto querés que revise? ⏰", "Elegir frecuencia",
                     [(f"freq:{h}", t, d) for h, t, d in FREQUENCIES])

    def on_ask_freq(self, wa_id, draft, text, reply_id):
        try:
            hours = int((reply_id or "").removeprefix("freq:"))
        except ValueError:
            m = re.search(r"\d+", text or "")
            hours = int(m.group()) if m else 0
        if hours not in {h for h, _, _ in FREQUENCIES}:
            return self.wa.text(wa_id, "Elegí una opción de la lista. 👆")
        draft["frequency_hours"] = hours
        self.db.set_state(wa_id, "confirm", draft)
        self.wa.buttons(wa_id, "Revisá tu alerta:\n\n" + self.summary(draft),
                        [("confirm", "✅ Confirmar"), ("cancel", "❌ Cancelar")])

    def on_confirm(self, wa_id, draft, text, reply_id):
        if reply_id != "confirm" and normalize(text) not in {"si", "sí", "ok", "dale", "confirmar"}:
            return self.wa.buttons(wa_id, "¿Confirmo la alerta?", [("confirm", "✅ Confirmar"), ("cancel", "❌ Cancelar")])
        self.db.add_alert(wa_id, draft)
        self.wa.text(wa_id, (
            "¡Listo! 🎉 Tu alerta quedó activa.\n\n"
            f"Te aviso por acá cuando aparezca algo a *{draft['destination_name']}* "
            f"por *{money(draft['max_price'], draft['currency'])}* o menos."))
        self.menu(wa_id)

    @staticmethod
    def summary(a: dict) -> str:
        freq = next(t for h, t, _ in FREQUENCIES if h == a["frequency_hours"])
        return (f"📍 {a['origin_name']} → *{a['destination_name']}*\n"
                f"💸 Hasta {money(a['max_price'], a['currency'])}\n"
                f"🧳 {TRIP_TYPES[a['trip_type']]}\n"
                f"⏰ {freq}")

    # ---------- mis alertas ----------
    def show_alerts(self, wa_id: str) -> None:
        items = self.db.list_alerts(wa_id)
        if not items:
            self.wa.text(wa_id, "Todavía no tenés alertas.")
            return self.menu(wa_id)
        self.db.set_state(wa_id, "manage", {})
        rows = []
        for a in items:
            status = "activa" if a["active"] else "⏸️ pausada"
            rows.append((f"alert:{a['id']}", f"{a['destination_name']}",
                         f"Hasta {money(a['max_price'], a['currency'])} · cada {a['frequency_hours']} h · {status}"))
        self.wa.list(wa_id, f"Tenés {len(items)} alerta(s). Elegí una para pausarla o borrarla.", "Ver alertas", rows)

    def on_manage(self, wa_id, draft, text, reply_id):
        if reply_id and reply_id.startswith("alert:"):
            alert = self.db.get_alert(wa_id, int(reply_id.removeprefix("alert:")))
            if not alert:
                return self.show_alerts(wa_id)
            self.db.set_state(wa_id, "manage", {"alert_id": alert["id"]})
            toggle = ("pause", "⏸️ Pausar") if alert["active"] else ("resume", "▶️ Reanudar")
            return self.wa.buttons(wa_id, self.summary(alert), [toggle, ("delete", "🗑️ Borrar"), ("menu", "↩️ Menú")])
        alert = self.db.get_alert(wa_id, draft.get("alert_id", -1))
        if not alert:
            return self.show_alerts(wa_id)
        if reply_id in {"pause", "resume"}:
            self.db.set_active(alert["id"], reply_id == "resume")
            self.wa.text(wa_id, "Alerta reanudada ▶️" if reply_id == "resume" else "Alerta pausada ⏸️")
        elif reply_id == "delete":
            self.db.delete_alert(alert["id"])
            self.wa.text(wa_id, f"Borré la alerta a {alert['destination_name']} 🗑️")
        else:
            return self.show_alerts(wa_id)
        self.menu(wa_id)
