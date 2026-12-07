from pathlib import Path

from bot.models import Deal, Watch
from bot.prices import find_prices, headline_price
from bot.sources import despegar, promociones_aereas, turismocity

FIX = Path(__file__).parent / "fixtures"


class FakeFetcher:
    def __init__(self, pages):
        self.pages = pages

    def get(self, url):
        return self.pages[url]

    get_html = get

    def browser_text(self, url, **_):
        return self.pages[url]

    def close(self):
        pass


def test_precios_formato_argentino():
    assert find_prices("a partir de U$D 1.068 finales") == [("USD", 1068)]
    assert find_prices("US$697 antes US$ 727") == [("USD", 697), ("USD", 727)]
    assert find_prices("desde $176.037 por persona") == [("ARS", 176037)]
    assert find_prices("USD 450,50") == [("USD", 450)]
    assert headline_price("Vuelos 2x1 a partir de U$D 264 desde Aeroparque") == ("USD", 264)


def test_promociones_filtra_por_destino_sin_tildes():
    w = Watch(name="Floripa", keywords=["florianopolis"], max_price={"USD": 300})
    f = FakeFetcher({promociones_aereas.FEED_URL: (FIX / "feed.xml").read_text(),
                     promociones_aereas.FEED_URL + "?paged=2": ""})
    deals = promociones_aereas.search(w, f)
    assert len(deals) == 1
    assert (deals[0].currency, deals[0].price, deals[0].kind) == ("USD", 264, "post")


def test_promociones_busca_tambien_en_categorias():
    w = Watch(name="Recife", keywords=["recife"])
    f = FakeFetcher({promociones_aereas.FEED_URL: (FIX / "feed.xml").read_text(),
                     promociones_aereas.FEED_URL + "?paged=2": ""})
    assert [d.price for d in promociones_aereas.search(w, f)] == [496]


def test_despegar_toma_el_minimo_de_las_tarjetas():
    html = (FIX / "despegar_mia.html").read_text()
    assert despegar.parse_route_page(html) == ("USD", 697)


def test_despegar_usa_meta_si_no_hay_tarjetas():
    html = '<html><head><meta name="description" content="Vuelos a Miami desde US$ 727 con Despegar"></head></html>'
    assert despegar.parse_route_page(html) == ("USD", 727)


def test_urls_automaticas():
    w = Watch(name="Miami", destination="MIA", destination_name="Miami")
    assert despegar.route_url(w) == (
        "https://www.despegar.com.ar/vuelos/bue/mia/vuelos-a-miami-desde-buenos+aires")
    w2 = Watch(name="Río", destination="RIO", destination_name="Río de Janeiro")
    assert turismocity.route_url(w2).endswith("BUE-Buenos_Aires-a-RIO-Rio_de_Janeiro")


def test_turismocity_ignora_montos_chicos_y_prefiere_dolares():
    text = "Cargos US$ 12 · Miami desde US$ 705 · Otra fecha US$ 690 · $ 950.000"
    assert turismocity.cheapest_in_text(text) == ("USD", 690)
