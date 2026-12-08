"""Buscadores con fechas, pasajeros y escalas.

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


@dataclass
class Query:
    origin: str           # código IATA de ciudad o aeropuerto (BUE, MIA…)
    destination: str
    depart: date
    ret: date | None      # None = solo ida
    adults: int = 1
    children: int = 0
    direct_only: bool = False

    @property
    def pax(self) -> int:
        return self.adults + self.children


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
    estimated: bool = False   # True si el total se calculó multiplicando un precio por persona
    extra: dict = field(default_factory=dict)


def _int(s: str) -> int:
    return int(re.sub(r"[^\d]", "", s) or 0)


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


def parse_google(labels: list[str], text: str, q: Query) -> Quote | None:
    """Google describe cada resultado en una etiqueta de accesibilidad, por ejemplo:
    'Desde 1399 dólares estadounidenses ida y vuelta en total. Vuelo directo con American…'.
    Si no están, usa el 'Más económicos desde USD 1,399' de la página."""
    best = None
    for lab in labels:
        low = lab.lower()
        m = re.search(r"(\d[\d.,]*)\s*d[oó]lares", low)
        if not m:
            continue
        price = _int(m.group(1))
        direct = bool(re.search(r"directo|sin escalas|nonstop", low))
        if q.direct_only and not direct:
            continue
        if price > 0 and (best is None or price < best[0]):
            best = (price, direct)
    if best is None and not q.direct_only:
        m = re.search(r"desde\s+(?:USD|US\$)\s?([\d.,]+)", text, re.I)
        if m:
            best = (_int(m.group(1)), None)
    if not best:
        return None
    return Quote("Google Flights", best[0], "USD", google_url(q), q.depart, q.ret, best[1])


def search_google(q: Query, f: Fetcher) -> Quote | None:
    page = f.browser_page(google_url(q), wait_ms=9000, aria=True)
    return parse_google(page["aria"], page["text"], q)


# ---------------- Kayak ----------------

def kayak_url(q: Query) -> str:
    dates = f"{q.depart}" + (f"/{q.ret}" if q.ret else "")
    who = ""
    if q.adults > 1 or q.children:
        who = f"/{q.adults}adults"
    if q.children:
        who += "/children-" + "-".join(["10"] * q.children)
    return f"https://www.kayak.com.ar/flights/{q.origin}-{q.destination}/{dates}{who}?sort=price_a"


def parse_kayak(text: str, q: Query) -> Quote | None:
    """En el panel de filtros Kayak muestra el más barato por cantidad de escalas:
    'Escalas Directo $ 1.160.593 1 escala $ 1.277.130 2 escalas o más $ …'.
    Son precios por persona en pesos."""
    flat = " ".join(text.split())
    direct = re.search(r"Directo\s*\$\s*([\d.]+)", flat)
    others = [re.search(r"1 escala\s*\$\s*([\d.]+)", flat), re.search(r"2 escalas o m[aá]s\s*\$\s*([\d.]+)", flat)]
    options = []
    if direct:
        options.append((_int(direct.group(1)), True))
    if not q.direct_only:
        options += [(_int(m.group(1)), False) for m in others if m]
    options = [o for o in options if o[0] > 1000]
    if not options:
        return None
    per_person, is_direct = min(options)
    return Quote("Kayak", per_person * q.pax, "ARS", kayak_url(q), q.depart, q.ret, is_direct,
                 note=f"$ {per_person:,} por persona".replace(",", "."), estimated=q.pax > 1)


def search_kayak(q: Query, f: Fetcher) -> Quote | None:
    page = f.browser_page(kayak_url(q), wait_ms=20000)
    return parse_kayak(page["text"], q)


# ---------------- Aerolíneas Argentinas ----------------

def aerolineas_url(q: Query) -> str:
    kind = "ROUND_TRIP" if q.ret else "ONE_WAY"
    legs = f"&leg={q.origin}-{q.destination}-{q.depart:%Y%m%d}"
    if q.ret:
        legs += f"&leg={q.destination}-{q.origin}-{q.ret:%Y%m%d}"
    return (f"https://www.aerolineas.com.ar/flights-offers?adt={q.adults}&inf=0&chd={q.children}"
            f"&flexDates=false&cabinClass=Economy&flightType={kind}{legs}")


def parse_aerolineas(text: str, q: Query) -> Quote | None:
    """Toma el precio más bajo en pesos de la página de ofertas (precio por adulto)."""
    flat = " ".join(text.split())
    prices = [_int(p) for p in re.findall(r"ARS\s?([\d.]{5,})", flat)]
    prices = [p for p in prices if p > 10000]
    if not prices:
        return None
    per_person = min(prices)
    return Quote("Aerolíneas Argentinas", per_person * q.pax, "ARS", aerolineas_url(q), q.depart, q.ret,
                 None, note=f"$ {per_person:,} por persona".replace(",", "."), estimated=q.pax > 1)


def search_aerolineas(q: Query, f: Fetcher) -> Quote | None:
    page = f.browser_page(aerolineas_url(q), wait_ms=15000)
    return parse_aerolineas(page["text"], q)


ENGINES = {
    "google": search_google,
    "kayak": search_kayak,
    "aerolineas": search_aerolineas,
}
