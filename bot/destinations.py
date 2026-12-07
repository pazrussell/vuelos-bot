"""Destinos conocidos: lo que escribe la persona → código IATA + nombre para las URLs."""
from __future__ import annotations

from dataclasses import dataclass, field

from .prices import normalize


@dataclass(frozen=True)
class Place:
    code: str
    name: str                       # como aparece en URLs de Despegar/Turismocity
    aliases: tuple[str, ...] = field(default_factory=tuple)

    @property
    def keywords(self) -> list[str]:
        return [normalize(self.name), *self.aliases]


PLACES = [
    # Argentina
    Place("BUE", "Buenos Aires", ("bs as", "baires", "capital", "caba", "aeroparque", "ezeiza")),
    Place("COR", "Cordoba"), Place("ROS", "Rosario"), Place("MDZ", "Mendoza"),
    Place("BRC", "San Carlos de Bariloche", ("bariloche",)), Place("SLA", "Salta"),
    Place("JUJ", "San Salvador de Jujuy", ("jujuy",)), Place("IGR", "Puerto Iguazu", ("iguazu", "cataratas")),
    Place("USH", "Ushuaia"), Place("FTE", "El Calafate", ("calafate",)),
    Place("MDQ", "Mar del Plata", ("mardel",)), Place("TUC", "San Miguel de Tucuman", ("tucuman",)),
    Place("NQN", "Neuquen"), Place("PMY", "Puerto Madryn", ("madryn",)), Place("REL", "Trelew"),
    Place("UAQ", "San Juan"), Place("BHI", "Bahia Blanca"), Place("CRD", "Comodoro Rivadavia", ("comodoro",)),
    Place("CPC", "San Martin de los Andes", ("chapelco", "san martin de los andes")),
    Place("CNQ", "Corrientes"), Place("PSS", "Posadas"),
    # Brasil
    Place("RIO", "Rio de Janeiro", ("rio", "buzios", "arraial")), Place("SAO", "Sao Paulo", ("san pablo",)),
    Place("FLN", "Florianopolis", ("floripa", "florianopolis")), Place("SSA", "Salvador", ("salvador de bahia",)),
    Place("REC", "Recife", ("porto de galinhas",)), Place("MCZ", "Maceio", ("maragogi",)),
    Place("NAT", "Natal"), Place("FOR", "Fortaleza"), Place("BPS", "Porto Seguro"),
    Place("POA", "Porto Alegre"), Place("NVT", "Navegantes", ("camboriu", "balneario camboriu")),
    # Latinoamérica y Caribe
    Place("SCL", "Santiago de Chile", ("santiago",)), Place("LIM", "Lima"), Place("CUZ", "Cusco", ("cuzco", "machu picchu")),
    Place("BOG", "Bogota"), Place("CTG", "Cartagena"), Place("MDE", "Medellin"), Place("ADZ", "San Andres"),
    Place("MVD", "Montevideo"), Place("PDP", "Punta del Este"), Place("ASU", "Asuncion"),
    Place("MEX", "Ciudad de Mexico", ("mexico df", "cdmx")), Place("CUN", "Cancun", ("playa del carmen", "tulum", "riviera maya")),
    Place("PUJ", "Punta Cana"), Place("HAV", "La Habana", ("habana", "cuba")), Place("PTY", "Panama"),
    Place("AUA", "Aruba"), Place("CUR", "Curazao", ("curacao",)), Place("UIO", "Quito"),
    Place("VVI", "Santa Cruz de la Sierra", ("santa cruz",)), Place("SJO", "San Jose de Costa Rica", ("costa rica",)),
    # Norteamérica
    Place("MIA", "Miami"), Place("NYC", "Nueva York", ("new york",)), Place("MCO", "Orlando", ("disney",)),
    Place("LAX", "Los Angeles"), Place("LAS", "Las Vegas"), Place("SFO", "San Francisco"),
    Place("YTO", "Toronto"), Place("YMQ", "Montreal"),
    # Europa, Asia, Oceanía
    Place("MAD", "Madrid"), Place("BCN", "Barcelona"), Place("ROM", "Roma", ("rome",)),
    Place("MIL", "Milan"), Place("PAR", "Paris"), Place("LON", "Londres", ("london",)),
    Place("LIS", "Lisboa"), Place("AMS", "Amsterdam"), Place("FRA", "Frankfurt", ("francfort",)),
    Place("BER", "Berlin"), Place("ATH", "Atenas"), Place("IST", "Estambul", ("istanbul", "turquia")),
    Place("DXB", "Dubai"), Place("TYO", "Tokio", ("tokyo", "japon")), Place("BKK", "Bangkok", ("tailandia",)),
    Place("SYD", "Sidney", ("sydney",)), Place("AKL", "Auckland", ("nueva zelanda",)),
]

_BY_CODE = {p.code: p for p in PLACES}


def lookup(text: str) -> Place | None:
    """Busca un destino por nombre, alias o código IATA. Tolera tildes y mayúsculas."""
    t = normalize(text).strip(" .!?¿¡")
    if not t:
        return None
    if len(t) == 3 and t.upper() in _BY_CODE:
        return _BY_CODE[t.upper()]
    for p in PLACES:  # coincidencia exacta con nombre o alias
        if t in p.keywords:
            return p
    for p in PLACES:  # el texto contiene el nombre ("quiero ir a madrid")
        if any(len(k) > 3 and k in t for k in p.keywords):
            return p
    for p in PLACES:  # el nombre contiene el texto ("bari" → bariloche)
        if len(t) >= 4 and any(k.startswith(t) for k in p.keywords):
            return p
    if len(t) == 3 and t.isalpha():  # código IATA que no está en la lista
        return Place(t.upper(), t.upper())
    return None


def display(place: Place) -> str:
    """Nombre lindo para mostrar (primera letra en mayúscula de cada palabra relevante)."""
    small = {"de", "del", "la", "los", "las"}
    return " ".join(w if w in small else w.capitalize() for w in place.name.lower().split())
