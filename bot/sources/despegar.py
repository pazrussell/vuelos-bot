"""Despegar: página de ruta /vuelos/{origen}/{destino}/..., que trae el precio 'desde' en el HTML."""
from __future__ import annotations

import re
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from ..fetch import Fetcher
from ..models import Deal, Watch
from ..prices import find_prices, normalize


def route_url(watch: Watch) -> str:
    if watch.despegar_url:
        return watch.despegar_url
    dest = quote_plus(normalize(watch.destination_name or watch.name))
    orig = quote_plus(normalize(watch.origin_name))
    return (f"https://www.despegar.com.ar/vuelos/{watch.origin.lower()}/"
            f"{watch.destination.lower()}/vuelos-a-{dest}-desde-{orig}")


def parse_route_page(html: str) -> tuple[str, int] | None:
    """Precio más bajo de la ruta. Prioriza las tarjetas 'Precio por persona desde';
    si no hay, usa la meta description ('... desde US$ 727 con Despegar')."""
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)

    candidates = []
    for m in re.finditer(r"precio\s+(?:ida y vuelta\s+)?por persona\s+desde", text, re.I):
        found = find_prices(text[m.end(): m.end() + 40])
        if found:
            candidates.append(found[0])
    if candidates:
        # Si hay precios en dólares y en pesos, se queda con la moneda más frecuente.
        cur = max({c for c, _ in candidates}, key=lambda c: sum(1 for x, _ in candidates if x == c))
        return cur, min(p for c, p in candidates if c == cur)

    meta = soup.find("meta", attrs={"name": "description"})
    if meta and meta.get("content"):
        idx = normalize(meta["content"]).find("desde")
        found = find_prices(meta["content"][idx:] if idx >= 0 else meta["content"])
        if found:
            return found[0]
    return None


def search(watch: Watch, fetcher: Fetcher) -> list[Deal]:
    url = route_url(watch)
    price = parse_route_page(fetcher.get_html(url))
    if not price:
        return []
    return [Deal(
        source="Despegar",
        watch=watch.name,
        title=f"{watch.origin} → {watch.destination} ({watch.destination_name or watch.name})",
        url=url,
        currency=price[0],
        price=price[1],
    )]
