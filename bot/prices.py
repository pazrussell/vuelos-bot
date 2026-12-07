"""Detección de precios en texto en castellano (formato argentino)."""
from __future__ import annotations

import re
import unicodedata

# Símbolos de dólar primero (más largos) para que "US$" no se lea como "$" (pesos).
_PRICE_RE = re.compile(
    r"(U\$D|U\$S|US\$|USD|U\$|ARS|\$)\s?"
    r"(\d{1,3}(?:\.\d{3})+|\d+)"  # 1.068 / 176.037 / 697
    r"(?:,\d{1,2})?",             # decimales opcionales, se descartan
    re.IGNORECASE,
)
_USD = {"U$D", "U$S", "US$", "USD", "U$"}


def strip_accents(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c))


def normalize(text: str) -> str:
    """Minúsculas y sin tildes, para comparar palabras clave."""
    return strip_accents(text).lower()


def find_prices(text: str) -> list[tuple[str, int]]:
    """Devuelve [(moneda, monto)] en el orden en que aparecen. Moneda: 'USD' o 'ARS'."""
    out = []
    for sym, amount in _PRICE_RE.findall(text or ""):
        currency = "USD" if sym.upper() in _USD else "ARS"
        out.append((currency, int(amount.replace(".", ""))))
    return out


def headline_price(text: str) -> tuple[str, int] | None:
    """Precio 'a partir de' / 'desde' si existe; si no, el primero que aparezca."""
    norm = normalize(text)
    for marker in ("a partir de", "desde"):
        idx = norm.find(marker)
        if idx != -1:
            found = find_prices(text[idx:])
            if found:
                return found[0]
    found = find_prices(text)
    return found[0] if found else None
