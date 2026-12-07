from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Watch:
    """Un destino a vigilar, tal como se define en config.yaml."""
    name: str
    origin: str = "BUE"
    destination: str = ""
    origin_name: str = "Buenos Aires"
    destination_name: str = ""
    keywords: list[str] = field(default_factory=list)
    max_price: dict[str, int] = field(default_factory=dict)  # {"USD": 750, "ARS": 900000}
    sources: list[str] = field(default_factory=lambda: ["promociones_aereas", "despegar", "turismocity"])
    despegar_url: str | None = None
    turismocity_url: str | None = None

    def threshold(self, currency: str | None) -> int | None:
        return self.max_price.get(currency) if currency else None


@dataclass
class Deal:
    source: str
    watch: str
    title: str
    url: str
    price: int | None = None
    currency: str | None = None
    # "post": una publicación de oferta (se avisa una sola vez)
    # "price": precio de una ruta que se consulta en cada corrida
    kind: str = "price"
    package: bool = False  # True si es un paquete (vuelo + hotel)

    @property
    def key(self) -> str:
        return f"{self.source}|{self.watch}|{self.url if self.kind == 'post' else 'route'}"

    def price_label(self) -> str:
        if self.price is None:
            return "precio no detectado"
        symbol = "US$" if self.currency == "USD" else "$"
        return f"{symbol} {self.price:,}".replace(",", ".")
