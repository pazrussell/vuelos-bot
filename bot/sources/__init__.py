from . import despegar, promociones_aereas, turismocity

SOURCES = {
    "promociones_aereas": promociones_aereas.search,
    "despegar": despegar.search,
    "turismocity": turismocity.search,
}
