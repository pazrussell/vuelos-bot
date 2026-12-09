"""Buscadores con fechas, pasajeros, escalas y equipaje. Cada uno devuelve VARIAS opciones.

Fuentes que responden desde servidores (probado en GitHub Actions, dic. 2026):
    Google Flights, Kayak y Aerolíneas Argentinas (con navegador).
Despegar, Turismocity, Almundo, Flybondi, JetSMART y Skyscanner bloquean servidores.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import quote

from .fetch import Fetcher

# Equipaje: lo que la persona va a llevar (además de la mochila / artículo personal)
LUGGAGE = {
    "personal": "Solo mochila",
    "carry": "Carry on",
    "checked": "Valija despachada",
    "both": "Carry on y valija",
}


@dataclass
class Query:
    origin: str           # código IATA de ciudad o aeropuerto (BUE, MIA…)
    destination: str
    depart: date
    ret: date | None      # None = solo ida
    adults: int = 1
    children: int = 0
    direct_only: bool = False
    luggage: str = "personal"

    @property
    def pax(self) -> int:
        return self.adults + self.children

    @property
    def carry_on(self) -> bool:
        return self.luggage in ("carry", "both")

    @property
    def checked_bag(self) -> bool:
        return self.luggage in ("checked", "both")


@dataclass
class Quote:
    source: str
    total: int            # precio total para todos los pasajeros, en `currency`
    currency: str         # USD o ARS
    url: str
    depart: date | None = None
    ret: date | None = None
    direct: bool | None = None
    note: str = ""
    estimated: bool = False      # True si el total se calculó multiplicando un precio por persona
    bags_included: bool = False  # True si el precio ya suma el equipaje elegido
    extra: dict = field(default_factory=dict)


def _int(s: str) -> int:
    return int(re.sub(r"[^\d]", "", s) or 0)


def _dedupe(quotes: list[Quote], limit: int) -> list[Quote]:
    seen, out = set(), []
    for q in sorted(quotes, key=lambda x: x.total):
        k = (q.total, q.note, q.direct)
        if k not in seen:
            seen.add(k)
            out.append(q)
    return out[:limit]


# ---------------- Google Flights ----------------

def google_url(q: Query) -> str:
    who = f"{q.adults} adult{'s' if q.adults > 1 else ''}"
    if q.children:
        who += f" {q.children} child{'ren' if q.children > 1 else ''}"
    kind = "nonstop flights" if q.direct_only else "flights"
    if q.ret:
        text = f"{kind} to {q.destination} from {q.origin} on {q.depart} through {q.ret} {who}"
    else:
        text = f"one way {kind} to {q.destination} from {q.origin} on {q.depart} {who}"
    return f"https://www.google.com/travel/flights?q={quote(text)}&curr=USD&hl=es-419&gl=ar"


def parse_google(labels: list[str], text: str, q: Query, limit: int = 8) -> list[Quote]:
    """Google describe cada resultado en una etiqueta de accesibilidad, por ejemplo:
    'Desde 1399 dólares estadounidenses ida y vuelta en total. Vuelo directo con American…'.
    Si no están, usa el 'Más económicos desde USD 1,399' de la página."""
    url = google_url(q)
    out = []
    for lab in labels:
        low = lab.lower()
        m = re.search(r"(\d[\d.,]*)\s*d[oó]lares", low)
        if not m:
            continue
        price = _int(m.group(1))
        direct = bool(re.search(r"directo|sin escalas|nonstop", low))
        if q.direct_only and not direct or price <= 0:
            continue
        airline = re.search(r"\bcon ([A-ZÁÉÍÓÚ][\w.&' -]+?)(?:\.|,| y | sale| que)", lab)
        out.append(Quote("Google Flights", price, "USD", url, q.depart, q.ret, direct,
                         note=airline.group(1).strip() if airline else ""))
    if not out and not q.direct_only:
        m = re.search(r"desde\s+(?:USD|US\$)\s?([\d.,]+)", text, re.I)
        if m:
            out.append(Quote("Google Flights", _int(m.group(1)), "USD", url, q.depart, q.ret, None))
    return _dedupe(out, limit)


def search_google(q: Query, f: Fetcher) -> list[Quote]:
    page = f.browser_page(google_url(q), wait_ms=30000, aria=True,
                          ready=r"d[oó]lares estadounidenses|desde USD|No se encontraron|No hay vuelos")
    return parse_google(page["aria"], page["text"], q)


# ---------------- Kayak ----------------

def kayak_url(q: Query) -> str:
    dates = f"{q.depart}" + (f"/{q.ret}" if q.ret else "")
    who = ""
    if q.adults > 1 or q.children:
        who = f"/{q.adults}adults"
    if q.children:
        who += "/children-" + "-".join(["10"] * q.children)
    # Calculadora de cargos de Kayak: suma al precio el carry on (cfc) y la valija (bfc)
    fees = []
    if q.carry_on:
        fees.append("cfc=1")
    if q.checked_bag:
        fees.append("bfc=1")
    fs = f"&fs={';'.join(fees)}" if fees else ""
    return f"https://www.kayak.com.ar/flights/{q.origin}-{q.destination}/{dates}{who}?sort=price_a{fs}"


def parse_kayak(text: str, q: Query) -> list[Quote]:
    """En el panel de filtros Kayak muestra el más barato por cantidad de escalas:
    'Escalas Directo $ 1.160.593 1 escala $ 1.277.130 2 escalas o más $ …'.
    Son precios por persona en pesos."""
    flat = " ".join(text.split())
    found = [("Directo", True, re.search(r"Directo\s*\$\s*([\d.]+)", flat)),
             ("1 escala", False, re.search(r"1 escala\s*\$\s*([\d.]+)", flat)),
             ("2 escalas o más", False, re.search(r"2 escalas o m[aá]s\s*\$\s*([\d.]+)", flat))]
    out = []
    for label, direct, m in found:
        if not m or (q.direct_only and not direct):
            continue
        pp = _int(m.group(1))
        if pp <= 1000:
            continue
        out.append(Quote("Kayak", pp * q.pax, "ARS", kayak_url(q), q.depart, q.ret, direct,
                         note=f"$ {pp:,} por persona".replace(",", "."), estimated=q.pax > 1,
                         bags_included=q.luggage != "personal"))
    return _dedupe(out, 3)


class Blocked(RuntimeError):
    """El sitio pidió verificación de "no soy un robot"."""


def search_kayak(q: Query, f: Fetcher) -> list[Quote]:
    page = f.browser_page(kayak_url(q), wait_ms=25000,
                          ready=r"Directo\s*\$|escalas? (?:o más )?\s*\$|Verificación de seguridad")
    if re.search(r"Verificación de seguridad|Confirmá que sos un usuario", page["text"], re.I):
        raise Blocked("Kayak pidió verificación de seguridad")
    return parse_kayak(page["text"], q)


# ---------------- Aerolíneas Argentinas ----------------

def aerolineas_url(q: Query) -> str:
    kind = "ROUND_TRIP" if q.ret else "ONE_WAY"
    legs = f"&leg={q.origin}-{q.destination}-{q.depart:%Y%m%d}"
    if q.ret:
        legs += f"&leg={q.destination}-{q.origin}-{q.ret:%Y%m%d}"
    return (f"https://www.aerolineas.com.ar/flights-offers?adt={q.adults}&inf=0&chd={q.children}"
            f"&flexDates=false&cabinClass=Economy&flightType={kind}{legs}")


def parse_aerolineas(text: str, q: Query) -> list[Quote]:
    """Los precios en pesos de la página de ofertas (por adulto). Devuelve los 2 más bajos."""
    flat = " ".join(text.split())
    prices = sorted({_int(p) for p in re.findall(r"ARS\s?([\d.]{5,})", flat)} - {0})
    prices = [p for p in prices if p > 10000][:2]
    return [Quote("Aerolíneas Argentinas", pp * q.pax, "ARS", aerolineas_url(q), q.depart, q.ret, None,
                  note=f"$ {pp:,} por persona".replace(",", "."), estimated=q.pax > 1) for pp in prices]


def search_aerolineas(q: Query, f: Fetcher) -> list[Quote]:
    page = f.browser_page(aerolineas_url(q), wait_ms=25000, ready=r"ARS\s?\d",
                          context=r"Importante|por pasajero|por adulto|precio final|total|ARS\s?\d")
    return parse_aerolineas(page["text"], q)


ENGINES = {
    "google": search_google,
    "kayak": search_kayak,
    "aerolineas": search_aerolineas,
}
