"""Publicaciones de ofertas (blogs con RSS): Promociones Aéreas y Secret Flying."""
from __future__ import annotations

import re
from dataclasses import dataclass

import feedparser

from .fetch import Fetcher
from .prices import headline_price, normalize

PROMOS_FEED = "https://www.promociones-aereas.com.ar/feed/"
SECRET_FLYING_FEED = "https://www.secretflying.com/feed/"


@dataclass
class Post:
    source: str
    title: str
    url: str
    price: int | None       # por persona
    currency: str | None
    package: bool
    text: str               # título + categorías, normalizado, para buscar destino/origen


def parse_feed(xml: str) -> list[dict]:
    parsed = feedparser.parse(xml)
    return [{"title": e.get("title", ""), "link": e.get("link", ""),
             "categories": [t.get("term", "") for t in e.get("tags", [])]} for e in parsed.entries]


def promociones(f: Fetcher) -> list[Post]:
    items = parse_feed(f.get(PROMOS_FEED))
    try:
        items += parse_feed(f.get(PROMOS_FEED + "?paged=2"))
    except Exception:
        pass
    out = []
    for it in items:
        text = normalize(" ".join([it["title"], *it["categories"]]))
        price = headline_price(it["title"])
        out.append(Post("Promociones Aéreas", it["title"], it["link"],
                        price[1] if price else None, price[0] if price else None,
                        "paquete" in text, text))
    return out


def secret_flying(f: Fetcher) -> list[Post]:
    """Títulos en inglés: 'Buenos Aires, Argentina to Miami, USA for only $500 USD roundtrip'."""
    out = []
    for it in parse_feed(f.get(SECRET_FLYING_FEED)):
        m = re.search(r"\$\s?(\d[\d,]*)\s*USD", it["title"])
        out.append(Post("Secret Flying", it["title"], it["link"],
                        int(m.group(1).replace(",", "")) if m else None, "USD" if m else None,
                        False, normalize(" ".join([it["title"], *it["categories"]]))))
    return out


FEEDS = {"promociones": promociones, "secretflying": secret_flying}


def matches(post: Post, dest_keywords: list[str], origin_keywords: list[str]) -> bool:
    if not any(k and k in post.text for k in dest_keywords):
        return False
    if post.source == "Secret Flying":
        # publica salidas de todo el mundo: exigimos que salga de la ciudad de origen
        head = post.text.split(" to ")[0]
        return any(k and k in head for k in origin_keywords)
    return True
