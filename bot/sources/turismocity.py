"""Turismocity: bloquea pedidos HTTP simples, así que se abre con un navegador real (Playwright)
y se lee el texto visible. Es la fuente más frágil: si cambia el diseño, ajustar acá.
Con DEBUG_DIR=debug se guardan captura y texto de la página para revisar qué ve el bot."""
from __future__ import annotations

from ..fetch import Fetcher
from ..models import Deal, Watch
from ..prices import find_prices, strip_accents

# Debajo de esto se asume que no es una tarifa (cargos, millas, etc.).
MIN_PLAUSIBLE = {"USD": 40, "ARS": 30000}


def route_url(watch: Watch) -> str:
    if watch.turismocity_url:
        return watch.turismocity_url
    o = strip_accents(watch.origin_name).replace(" ", "_")
    d = strip_accents(watch.destination_name or watch.name).replace(" ", "_")
    return (f"https://www.turismocity.com.ar/vuelos-baratos-de-"
            f"{watch.origin.upper()}-{o}-a-{watch.destination.upper()}-{d}")


def cheapest_in_text(text: str) -> tuple[str, int] | None:
    prices = [(c, p) for c, p in find_prices(text) if p >= MIN_PLAUSIBLE[c]]
    if not prices:
        return None
    usd = [p for c, p in prices if c == "USD"]
    if usd:
        return "USD", min(usd)
    return "ARS", min(p for _, p in prices)


def search(watch: Watch, fetcher: Fetcher) -> list[Deal]:
    url = route_url(watch)
    price = cheapest_in_text(fetcher.browser_text(url))
    if not price:
        return []
    return [Deal(
        source="Turismocity",
        watch=watch.name,
        title=f"{watch.origin} → {watch.destination} ({watch.destination_name or watch.name})",
        url=url,
        currency=price[0],
        price=price[1],
    )]
