"""La charla con el bot: menú, alta de alertas paso a paso y administración.

Orden de preguntas:
    1. ¿En qué fecha querés viajar?      (un mes, un rango de meses o de días)
    2. ¿Desde dónde salís?
    3. ¿Hacia dónde viajás?
    4. ¿Cuántas personas? Adultos y niños
    5. ¿Vuelo directo o con escalas?
    6. ¿Vuelos, paquetes o ambos?
    6b. ¿Ida y vuelta o solo ida?        (solo si incluye vuelos)
    6c. ¿Qué equipaje llevás?            (solo si incluye vuelos)
    6d. ¿Cuántos días te quedás?         (solo si es ida y vuelta y las fechas no lo dicen)
    7. ¿Cuánto estás dispuesto a pagar en total?
    8. ¿Cada cuánto reviso?
Al confirmar, la primera búsqueda arranca en el momento.
"""
from __future__ import annotations

import re
from datetime import date

from .dates import parse_dates
from .db import MAX_ALERTS, DB
from .destinations import Place, display, lookup
from .prices import find_prices, normalize
from .search import LUGGAGE
from .whatsapp import WhatsApp

ORIGINS = [("BUE", "Buenos Aires"), ("COR", "Córdoba"), ("ROS", "Rosario"),
           ("MDZ", "Mendoza"), ("TUC", "Tucumán"), ("SLA", "Salta"), ("NQN", "Neuquén"),
           ("MDQ", "Mar del Plata"), ("BRC", "Bariloche")]
PRODUCTS = {"flights": "Vuelos", "packages": "Paquetes", "both": "Vuelos y paquetes"}
FREQUENCIES = [(15, "Cada 15 minutos", "Lo más seguido posible"),
               (30, "Cada 30 minutos", "48 revisiones por día"),
               (60, "Cada 1 hora", "24 revisiones por día"),
               (180, "Cada 3 horas", "8 revisiones por día"),
               (360, "Cada 6 horas", "4 revisiones por día"),
               (720, "Cada 12 horas", "A la mañana y a la noche")]
MENU_WORDS = {"hola", "menu", "menú", "inicio", "buenas", "hi", "start", "empezar", "volver"}
CANCEL_WORDS = {"cancelar", "salir", "basta", "chau"}
NUMBER_WORDS = {"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
                "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10}
CHILD_WORDS = r"ni[nñ]|nene|nena|chic|hij|menor|bebe|peque"


def money(amount: int, currency: str) -> str:
    symbol = "US$" if currency == "USD" else "$"
    return f"{symbol} {amount:,}".replace(",", ".")


def parse_budget(text: str) -> tuple[str, int] | None:
    """'700', 'usd 700', '700 dólares', '$900.000', '900 mil pesos', '1,5 millones' → (moneda, monto)."""
    found = find_prices(text)
    norm = normalize(text)
    if found and found[0][0] == "USD" and "mil" not in norm:
        return found[0]
    m = re.search(r"\d[\d.]*(?:,\d+)?", norm)
    if not m:
        return None
    raw = m.group()
    if "," in raw:  # "1,5 millones"
        amount = float(raw.replace(".", "").replace(",", "."))
    else:
        amount = int(raw.replace(".", "") or 0)
    if re.search(r"\bmillon", norm):
        amount *= 1_000_000
    elif re.search(r"\bmil\b|\bk\b", norm):
        amount *= 1000
    amount = int(amount)
    if amount <= 0:
        return None
    if any(w in norm for w in ("dolar", "usd", "u$s", "u$d", "us$", "verdes")):
        return "USD", amount
    if any(w in norm for w in ("peso", "ars")) or "$" in text:
        return "ARS", amount
    return ("USD", amount) if amount < 20000 else ("ARS", amount)


def parse_passengers(text: str) -> tuple[int, int] | None:
    """'2 adultos y 1 niño', 'dos', 'solo yo', '2 + 2 chicos' → (adultos, niños)."""
    t = normalize(text)
    if re.search(r"\bsolo yo\b|\byo solo\b|\byo sola\b|\bsola\b|\bsolo\b$", t):
        return 1, 0
    for w, n in NUMBER_WORDS.items():
        t = re.sub(rf"\b{w}\b", str(n), t)
    adults = children = None
    for num, word in re.findall(r"(\d+)\s*([a-z]*)", t):
        if re.match(CHILD_WORDS, word):
            children = (children or 0) + int(num)
        elif adults is None:
            adults = int(num)
        else:
            children = (children or 0) + int(num)
    if adults is None and children is None:
        return None
    adults = adults if adults is not None else 1
    children = children or 0
    if not (1 <= adults <= 9 and 0 <= children <= 8 and adults + children <= 9):
        return None
    return adults, children


def people_label(a: dict) -> str:
    s = f"{a['adults']} adulto{'s' if a['adults'] > 1 else ''}"
    if a["children"]:
        s += f" y {a['children']} niño{'s' if a['children'] > 1 else ''}"
    return s


def luggage_label(a: dict) -> str:
    return LUGGAGE.get(a.get("luggage") or "personal", "")


def trip_label(a: dict) -> str:
    if a["product"] == "packages":
        return f"Paquete (vuelo + hotel), {a['stay_days']} días" if a.get("stay_days") else "Paquete (vuelo + hotel)"
    kind = "Ida y vuelta" if a["trip"] == "roundtrip" else "Solo ida"
    if a["trip"] == "roundtrip" and a.get("stay_days"):
        kind += f", {a['stay_days']} días"
    return kind


class Bot:
    def __init__(self, db: DB, wa: WhatsApp, search_now=None):
        """search_now(): lanza la búsqueda ya mismo. Devuelve True si arrancó."""
        self.db, self.wa = db, wa
        self.search_now = search_now or (lambda: False)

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
            return self.wa.text(wa_id, "No tengo novedades guardadas por ahora. Te escribo apenas revise tus alertas. 🔎")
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
            "1. Creás una alerta: fechas, origen, destino, pasajeros, escalas, presupuesto total y "
            "cada cuánto querés que revise.\n"
            "2. Busco en Google Flights, Kayak, Aerolíneas Argentinas, Promociones Aéreas y Secret Flying.\n"
            "3. En cada revisión te escribo: si hay algo dentro de tu presupuesto te aviso con 🎉, "
            "y si no, te cuento lo más barato que encontré.\n\n"
            "Escribí *menu* en cualquier momento para volver, o *cancelar* para salir."))
        self.menu(wa_id)

    # ---------- 1. fechas ----------
    def start_new(self, wa_id: str) -> None:
        if len(self.db.list_alerts(wa_id)) >= MAX_ALERTS:
            self.wa.text(wa_id, f"Ya tenés {MAX_ALERTS} alertas, que es el máximo. Borrá alguna desde 📋 Mis alertas.")
            return self.menu(wa_id)
        self.db.set_state(wa_id, "ask_dates", {})
        self.wa.text(wa_id, (
            "¿En qué fecha querés viajar? 📅\n\n"
            "Podés escribir:\n"
            "• un mes: *marzo*\n"
            "• varios meses: *de marzo a mayo*\n"
            "• días: *del 10 al 20 de marzo* o *10/3 al 20/3*\n"
            "• o *cualquier fecha*"))

    def on_ask_dates(self, wa_id, draft, text, reply_id):
        r = parse_dates(text, date.today())
        if not r:
            return self.wa.text(wa_id, "No entendí la fecha 🤔. Probá así: *marzo*, *de marzo a mayo* o *del 10 al 20 de marzo*.")
        draft.update(date_start=r.start.isoformat(), date_end=r.end.isoformat(),
                     exact_days=r.exact_days, date_label=r.label())
        self.db.set_state(wa_id, "ask_origin", draft)
        self.wa.list(wa_id, f"📅 *{r.label()}* ✅\n\n¿Desde dónde salís?", "Elegir ciudad",
                     [(f"orig:{c}", n, "") for c, n in ORIGINS] + [("orig:other", "Otra ciudad", "La escribo yo")])

    # ---------- 2. origen ----------
    def on_ask_origin(self, wa_id, draft, text, reply_id):
        if reply_id == "orig:other":
            self.db.set_state(wa_id, "ask_origin_text", draft)
            return self.wa.text(wa_id, "Escribime desde qué ciudad salís.")
        code = (reply_id or "").removeprefix("orig:")
        names = dict(ORIGINS)
        if code in names:
            return self._set_origin(wa_id, draft, lookup(code) or Place(code, names[code]), names[code])
        place = lookup(text) if text else None
        if place:
            return self._set_origin(wa_id, draft, place, display(place))
        self.wa.text(wa_id, "Elegí una ciudad de la lista o escribí el nombre. 🙂")

    def on_ask_origin_text(self, wa_id, draft, text, reply_id):
        place = lookup(text)
        if not place:
            return self.wa.text(wa_id, "No reconocí esa ciudad. Probá de nuevo o con el código de aeropuerto (ej. *COR*).")
        self._set_origin(wa_id, draft, place, display(place))

    def _set_origin(self, wa_id, draft, place: Place, name: str):
        draft.update(origin=place.code, origin_name=name, origin_keywords=place.keywords)
        self.db.set_state(wa_id, "ask_dest", draft)
        self.wa.text(wa_id, f"Salís desde *{name}* ✅\n\n¿Hacia dónde viajás? 🌎\n\nEscribí la ciudad, por ejemplo *Madrid*, *Floripa* o *Miami*.")

    # ---------- 3. destino ----------
    def on_ask_dest(self, wa_id, draft, text, reply_id):
        place = lookup(text)
        if not place:
            return self.wa.text(wa_id, "No encontré ese destino 🤔. Probá con otro nombre o con el código de aeropuerto (ej. *MAD*).")
        if place.code == draft.get("origin"):
            return self.wa.text(wa_id, "El destino no puede ser igual al origen 😅. Escribí otra ciudad.")
        draft.update(destination=place.code, destination_name=display(place), keywords=place.keywords)
        self.db.set_state(wa_id, "ask_pax", draft)
        self.wa.text(wa_id, f"Destino: *{display(place)}* ✅\n\n¿Cuántas personas van a ser? 👨‍👩‍👧\n\n"
                            "Ejemplos: *2 adultos*, *2 adultos y 1 niño* o *solo yo*.")

    # ---------- 4. pasajeros ----------
    def on_ask_pax(self, wa_id, draft, text, reply_id):
        pax = parse_passengers(text)
        if not pax:
            return self.wa.text(wa_id, "No entendí cuántos son. Escribilo así: *2 adultos y 1 niño* (máximo 9 personas).")
        draft.update(adults=pax[0], children=pax[1])
        self.db.set_state(wa_id, "ask_stops", draft)
        self.wa.buttons(wa_id, f"👥 *{people_label(draft)}* ✅\n\n¿Querés vuelo directo o puede tener escalas?",
                        [("stops:direct", "✈️ Solo directo"), ("stops:any", "🔀 Con escalas")])

    # ---------- 5. escalas ----------
    def on_ask_stops(self, wa_id, draft, text, reply_id):
        choice = (reply_id or "").removeprefix("stops:")
        if choice not in {"direct", "any"}:
            w = normalize(text)
            choice = "direct" if "direct" in w else "any" if "escala" in w or "igual" in w else ""
        if not choice:
            return self.wa.text(wa_id, "Elegí una opción con los botones. 👆")
        draft["direct_only"] = choice == "direct"
        self.db.set_state(wa_id, "ask_product", draft)
        self.wa.buttons(wa_id, "¿Querés que busquemos vuelos o paquetes (vuelo + hotel)?",
                        [(f"prod:{k}", v) for k, v in PRODUCTS.items()])

    # ---------- 6. vuelos / paquetes ----------
    def on_ask_product(self, wa_id, draft, text, reply_id):
        prod = (reply_id or "").removeprefix("prod:")
        if prod not in PRODUCTS:
            w = normalize(text)
            prod = "both" if ("vuelo" in w and "paquete" in w) or "ambos" in w else \
                "packages" if "paquete" in w else "flights" if "vuelo" in w else ""
        if not prod:
            return self.wa.text(wa_id, "Elegí una opción con los botones. 👆")
        draft["product"] = prod
        if prod == "packages":
            draft["trip"] = "roundtrip"
            return self._after_trip(wa_id, draft)
        self.db.set_state(wa_id, "ask_trip", draft)
        self.wa.buttons(wa_id, "¿Es ida y vuelta o solo ida?",
                        [("trip:roundtrip", "↔️ Ida y vuelta"), ("trip:oneway", "➡️ Solo ida")])

    def on_ask_trip(self, wa_id, draft, text, reply_id):
        trip = (reply_id or "").removeprefix("trip:")
        if trip not in {"roundtrip", "oneway"}:
            w = normalize(text)
            trip = "oneway" if "solo ida" in w or w == "ida" else "roundtrip" if "vuelta" in w else ""
        if not trip:
            return self.wa.text(wa_id, "Elegí una opción con los botones. 👆")
        draft["trip"] = trip
        self.db.set_state(wa_id, "ask_luggage", draft)
        self.wa.list(wa_id, "¿Qué equipaje vas a llevar? 🧳\n\nSi elegís carry on o valija, busco precios que ya los incluyan "
                            "cuando el sitio lo permite.", "Elegir equipaje",
                     [("lug:personal", "🎒 Solo mochila", "Artículo personal debajo del asiento"),
                      ("lug:carry", "🧳 Carry on", "Valija chica de mano, en cabina"),
                      ("lug:checked", "🛄 Valija despachada", "Valija grande en bodega (23 kg)"),
                      ("lug:both", "🧳🛄 Carry on y valija", "Las dos")])

    def on_ask_luggage(self, wa_id, draft, text, reply_id):
        lug = (reply_id or "").removeprefix("lug:")
        if lug not in LUGGAGE:
            w = normalize(text)
            lug = "both" if ("carry" in w and "valija" in w) else "checked" if "valija" in w or "despach" in w \
                else "carry" if "carry" in w or "mano" in w else "personal" if "mochila" in w or "nada" in w else ""
        if not lug:
            return self.wa.text(wa_id, "Elegí una opción de la lista. 👆")
        draft["luggage"] = lug
        self._after_trip(wa_id, draft)

    def _after_trip(self, wa_id, draft):
        same_day = draft["date_start"] == draft["date_end"]
        needs_stay = draft["trip"] == "roundtrip" and (not draft["exact_days"] or same_day)
        if needs_stay:
            self.db.set_state(wa_id, "ask_stay", draft)
            return self.wa.text(wa_id, "¿Cuántos días te querés quedar, más o menos? 🗓️\n\nEscribí un número, por ejemplo *7*.")
        draft["stay_days"] = None
        self._ask_budget(wa_id, draft)

    def on_ask_stay(self, wa_id, draft, text, reply_id):
        t = normalize(text)
        for w, n in NUMBER_WORDS.items():
            t = re.sub(rf"\b{w}\b", str(n), t)
        m = re.search(r"\d+", t)
        days = int(m.group()) * (7 if "semana" in t else 1) if m else (7 if "semana" in t else 0)
        if not 1 <= days <= 60:
            return self.wa.text(wa_id, "Escribí la cantidad de días con un número, por ejemplo *7* o *2 semanas*.")
        draft["stay_days"] = days
        self._ask_budget(wa_id, draft)

    # ---------- 7. presupuesto total ----------
    def _ask_budget(self, wa_id, draft):
        self.db.set_state(wa_id, "ask_budget", draft)
        what = "el paquete completo" if draft["product"] == "packages" else \
            "los vuelos de ida y vuelta" if draft["trip"] == "roundtrip" else "los vuelos de ida"
        self.wa.text(wa_id, (
            f"¿Cuánto estás dispuesto a pagar *en total*? 💸\n\n"
            f"Es el total por {what}, para {people_label(draft)}.\n"
            "Ejemplos: *1500 dólares* o *$2.000.000*."))

    def on_ask_budget(self, wa_id, draft, text, reply_id):
        budget = parse_budget(text)
        if not budget:
            return self.wa.text(wa_id, "No entendí el monto. Escribilo así: *1500 dólares* o *$2.000.000*.")
        draft.update(currency=budget[0], max_total=budget[1])
        self.db.set_state(wa_id, "ask_freq", draft)
        self.wa.list(wa_id, f"Presupuesto total: *{money(budget[1], budget[0])}* ✅\n\n¿Cada cuánto querés que revise? ⏰",
                     "Elegir frecuencia", [(f"freq:{m}", t, d) for m, t, d in FREQUENCIES])

    # ---------- 8. frecuencia ----------
    def on_ask_freq(self, wa_id, draft, text, reply_id):
        try:
            minutes = int((reply_id or "").removeprefix("freq:"))
        except ValueError:
            minutes = 0
        if minutes not in {m for m, _, _ in FREQUENCIES}:
            return self.wa.text(wa_id, "Elegí una opción de la lista. 👆")
        draft["frequency_minutes"] = minutes
        self.db.set_state(wa_id, "confirm", draft)
        self.wa.buttons(wa_id, "Revisá tu alerta:\n\n" + self.summary(draft),
                        [("confirm", "✅ Confirmar"), ("cancel", "❌ Cancelar")])

    def on_confirm(self, wa_id, draft, text, reply_id):
        if reply_id != "confirm" and normalize(text) not in {"si", "ok", "dale", "confirmar"}:
            return self.wa.buttons(wa_id, "¿Confirmo la alerta?", [("confirm", "✅ Confirmar"), ("cancel", "❌ Cancelar")])
        freq = draft.pop("frequency_minutes")
        self.db.add_alert(wa_id, draft, freq)
        started = self._search_now()
        first = ("🔎 Ya empecé a buscar: en unos 5 minutos te mando las primeras opciones."
                 if started else "🔎 La primera búsqueda arranca en unos minutos.")
        self.wa.text(wa_id, (
            "¡Listo! 🎉 Tu alerta quedó activa.\n\n" + first + "\n\n"
            f"Después reviso {next(t for m, t, _ in FREQUENCIES if m == freq).lower()} y te escribo cada vez, "
            "siempre con al menos 3 opciones: 🎉 si algo entra en tu presupuesto, o 🔎 lo más barato que vi."))
        self.menu(wa_id)

    def _search_now(self) -> bool:
        try:
            return bool(self.search_now())
        except Exception:
            return False

    @staticmethod
    def summary(a: dict) -> str:
        freq = a.get("frequency_minutes")
        freq_txt = next((t for m, t, _ in FREQUENCIES if m == freq), "")
        lines = [f"📅 {a['date_label']}",
                 f"📍 {a['origin_name']} → *{a['destination_name']}*",
                 f"👥 {people_label(a)}",
                 f"✈️ {'Solo vuelo directo' if a['direct_only'] else 'Con o sin escalas'}",
                 f"🧳 {PRODUCTS[a['product']]} · {trip_label(a)}"
                 + (f" · {luggage_label(a)}" if a["product"] != "packages" else ""),
                 f"💸 Hasta {money(a['max_total'], a['currency'])} en total"]
        if freq_txt:
            lines.append(f"⏰ {freq_txt}")
        return "\n".join(lines)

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
            rows.append((f"alert:{a['id']}", a["destination_name"],
                         f"{a['date_label']} · hasta {money(a['max_total'], a['currency'])} · {status}"))
        self.wa.list(wa_id, f"Tenés {len(items)} alerta(s). Elegí una para verla, pausarla o borrarla.", "Ver alertas", rows)

    def on_manage(self, wa_id, draft, text, reply_id):
        if reply_id and reply_id.startswith("alert:"):
            alert = self.db.get_alert(wa_id, int(reply_id.removeprefix("alert:")))
            if not alert:
                return self.show_alerts(wa_id)
            self.db.set_state(wa_id, "manage", {"alert_id": alert["id"]})
            toggle = ("pause", "⏸️ Pausar") if alert["active"] else ("resume", "▶️ Reanudar")
            options = [("now", "🔎 Buscar ahora"), toggle, ("delete", "🗑️ Borrar")] if alert["active"] \
                else [toggle, ("delete", "🗑️ Borrar"), ("menu", "↩️ Menú")]
            return self.wa.buttons(wa_id, self.summary(alert), options)
        alert = self.db.get_alert(wa_id, draft.get("alert_id", -1))
        if not alert:
            return self.show_alerts(wa_id)
        if reply_id == "now":
            self.db.reset_checked(alert["id"])
            self.wa.text(wa_id, "🔎 Buscando… en unos 5 minutos te mando las opciones." if self._search_now()
                         else "🔎 La marqué para revisar en la próxima vuelta, en unos minutos.")
        elif reply_id in {"pause", "resume"}:
            self.db.set_active(alert["id"], reply_id == "resume")
            self.wa.text(wa_id, "Alerta reanudada ▶️" if reply_id == "resume" else "Alerta pausada ⏸️")
        elif reply_id == "delete":
            self.db.delete_alert(alert["id"])
            self.wa.text(wa_id, f"Borré la alerta a {alert['destination_name']} 🗑️")
        else:
            return self.show_alerts(wa_id)
        self.menu(wa_id)
