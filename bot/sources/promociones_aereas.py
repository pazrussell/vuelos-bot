"""promociones-aereas.com.ar: se lee su feed RSS (estable, no hace falta scrapear HTML)."""
from __future__ import annotations

import feedparser

from ..fetch import Fetcher
from ..models import Deal, Watch
from ..prices import headline_price, normalize

FEED_URL = "https://www.promociones-aereas.com.ar/feed/"
PAGES = 2  # ~20 publicaciones recientes; alcanza corriendo cada pocas horas


def parse_feed(xml: str) -> list[dict]:
    parsed = feedparser.parse(xml)
    return [
        {
            "title": e.get("title", ""),
            "link": e.get("link", ""),
            "categories": [t.get("term", "") for t in e.get("tags", [])],
        }
        for e in parsed.entries
    ]


def matches(item: dict, watch: Watch) -> bool:
    haystack = normalize(" ".join([item["title"], *item["categories"]]))
    words = watch.keywords or [watch.destination_name or watch.name]
    return any(normalize(w) in haystack for w in words if w)


def is_package(item: dict) -> bool:
    return "paquete" in normalize(" ".join([item["title"], *item["categories"]]))


def search(watch: Watch, fetcher: Fetcher) -> list[Deal]:
    items = []
    for page in range(1, PAGES + 1):
        url = FEED_URL if page == 1 else f"{FEED_URL}?paged={page}"
        try:
            items += parse_feed(fetcher.get(url))
        except Exception:
            if page == 1:
                raise
    deals = []
    for item in items:
        if not matches(item, watch):
            continue
        price = headline_price(item["title"])
        deals.append(Deal(
            source="Promociones Aéreas",
            watch=watch.name,
            title=item["title"],
            url=item["link"],
            currency=price[0] if price else None,
            price=price[1] if price else None,
            kind="post",
            package=is_package(item),
        ))
    return deals
