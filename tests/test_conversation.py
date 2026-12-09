import hashlib
import hmac
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from bot import checker, posts
from bot.conversation import Bot, parse_budget, parse_passengers
from bot.dates import departure_samples, parse_dates
from bot.db import DB
from bot.destinations import lookup
from bot.search import Query, Quote, parse_aerolineas, parse_google, parse_kayak
from bot.web import create_app, dispatch_if_due
from bot.whatsapp import WhatsApp, WhatsAppError

FIX = Path(__file__).parent / "fixtures"
ME = "5491112345678"
TODAY = date(2026, 12, 7)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr("bot.conversation.date", type("D", (), {"today": staticmethod(lambda: TODAY)}))
    db = DB(f"sqlite:///{tmp_path}/t.db")
    wa = WhatsApp(dry=True)
    return db, wa, Bot(db, wa)


def last(wa):
    return wa.outbox[-1]


def body(msg):
    if msg["type"] == "text":
        return msg["text"]["body"]
    return msg["interactive"]["body"]["text"]


def ids(msg):
    action = msg["interactive"]["action"]
    if "buttons" in action:
        return [b["reply"]["id"] for b in action["buttons"]]
    return [r["id"] for r in action["sections"][0]["rows"]]


def crear_alerta(bot, fechas="del 10 al 20 de marzo", origen="orig:BUE", destino="miami",
                 pax="2 adultos y 1 niño", escalas="stops:any", producto="prod:flights",
                 viaje="trip:roundtrip", equipaje="lug:carry", estadia=None, presupuesto="2500 dolares",
                 freq="freq:30"):
    bot.handle(ME, "Paz Russell", "hola")
    bot.handle(ME, None, "", "new")
    bot.handle(ME, None, fechas)
    bot.handle(ME, None, "", origen)
    bot.handle(ME, None, destino)
    bot.handle(ME, None, pax)
    bot.handle(ME, None, "", escalas)
    bot.handle(ME, None, "", producto)
    if producto != "prod:packages":
        bot.handle(ME, None, "", viaje)
        bot.handle(ME, None, "", equipaje)
    if estadia:
        bot.handle(ME, None, estadia)
    bot.handle(ME, None, presupuesto)
    bot.handle(ME, None, "", freq)
    bot.handle(ME, None, "", "confirm")


# ---------- interpretación de respuestas ----------

@pytest.mark.parametrize("text,start,end,exact", [
    ("marzo", date(2027, 3, 1), date(2027, 3, 31), False),
    ("de marzo a mayo", date(2027, 3, 1), date(2027, 5, 31), False),
    ("del 10 al 20 de marzo", date(2027, 3, 10), date(2027, 3, 20), True),
    ("10/3 al 20/3", date(2027, 3, 10), date(2027, 3, 20), True),
    ("15 de marzo", date(2027, 3, 15), date(2027, 3, 15), True),
    ("28/12 al 5/1", date(2026, 12, 28), date(2027, 1, 5), True),
    ("del 28 de febrero al 5 de marzo", date(2027, 2, 28), date(2027, 3, 5), True),
    ("diciembre", date(2026, 12, 8), date(2026, 12, 31), False),
])
def test_fechas(text, start, end, exact):
    r = parse_dates(text, TODAY)
    assert (r.start, r.end, r.exact_days) == (start, end, exact)


def test_fechas_invalidas():
    assert parse_dates("hola", TODAY) is None
    assert parse_dates("10/1/2020", TODAY) is None


def test_muestras_de_salida():
    s = departure_samples(date(2027, 3, 1), date(2027, 3, 31), 7)
    assert s == [date(2027, 3, 1), date(2027, 3, 8), date(2027, 3, 15), date(2027, 3, 22)]


@pytest.mark.parametrize("text,expected", [
    ("2 adultos y 1 niño", (2, 1)), ("dos", (2, 0)), ("solo yo", (1, 0)),
    ("1 adulto 2 nenes", (1, 2)), ("dos adultos y dos niños", (2, 2)), ("hola", None), ("12", None),
])
def test_pasajeros(text, expected):
    assert parse_passengers(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("1500 dólares", ("USD", 1500)), ("$2.000.000", ("ARS", 2000000)), ("2 millones", ("ARS", 2000000)),
    ("1,5 millones de pesos", ("ARS", 1500000)), ("usd 1200", ("USD", 1200)), ("no sé", None),
])
def test_presupuesto(text, expected):
    assert parse_budget(text) == expected


def test_destinos():
    assert lookup("Floripa").code == "FLN"
    assert lookup("quiero ir a madrid").code == "MAD"
    assert lookup("asdfgh") is None


# ---------- conversación ----------

def test_orden_de_preguntas_y_alerta_guardada(env):
    db, wa, bot = env
    crear_alerta(bot)
    textos = [body(m) for m in wa.outbox if m["type"] in ("text", "interactive")]
    orden = ["¿En qué fecha", "¿Desde dónde salís", "¿Hacia dónde viajás", "¿Cuántas personas",
             "vuelo directo o puede tener escalas", "vuelos o paquetes", "ida y vuelta o solo ida",
             "¿Qué equipaje", "pagar *en total*", "¿Cada cuánto"]
    posiciones = [next(i for i, t in enumerate(textos) if o in t) for o in orden]
    assert posiciones == sorted(posiciones)
    [a] = db.list_alerts(ME)
    assert (a["date_start"], a["date_end"], a["origin"], a["destination"], a["adults"], a["children"],
            a["direct_only"], a["product"], a["trip"], a["max_total"], a["currency"], a["frequency_minutes"]) == \
        ("2027-03-10", "2027-03-20", "BUE", "MIA", 2, 1, False, "flights", "roundtrip", 2500, "USD", 30)
    assert a["luggage"] == "carry"
    assert any("Revisá tu alerta" in t and "2 adultos y 1 niño" in t and "Ida y vuelta" in t
               and "Carry on" in t for t in textos)


def test_pregunta_dias_de_estadia_si_las_fechas_son_un_mes(env):
    db, wa, bot = env
    crear_alerta(bot, fechas="marzo", estadia="2 semanas")
    a = db.list_alerts(ME)[0]
    assert a["stay_days"] == 14 and a["exact_days"] is False


def test_solo_ida_no_pregunta_estadia(env):
    db, wa, bot = env
    crear_alerta(bot, fechas="marzo", viaje="trip:oneway")
    assert db.list_alerts(ME)[0]["trip"] == "oneway"
    assert not any("Cuántos días" in body(m) for m in wa.outbox)


def test_paquetes_no_pregunta_ida_y_vuelta(env):
    db, wa, bot = env
    crear_alerta(bot, producto="prod:packages", presupuesto="3000 dolares")
    a = db.list_alerts(ME)[0]
    assert a["product"] == "packages" and a["trip"] == "roundtrip"
    assert any("el paquete completo" in body(m) for m in wa.outbox)


def test_fecha_que_no_entiende(env):
    db, wa, bot = env
    bot.handle(ME, None, "", "new")
    bot.handle(ME, None, "el finde largo")
    assert "No entendí la fecha" in body(last(wa))
    assert db.get_user(ME)["state"] == "ask_dates"


def test_frecuencias_disponibles(env):
    db, wa, bot = env
    crear_alerta(bot, freq="freq:60")
    lista = next(m for m in wa.outbox if m["type"] == "interactive" and "¿Cada cuánto" in body(m))
    assert ids(lista) == ["freq:15", "freq:30", "freq:60", "freq:180", "freq:360", "freq:720"]


def test_mis_alertas_pausar_y_borrar(env):
    db, wa, bot = env
    crear_alerta(bot)
    aid = db.list_alerts(ME)[0]["id"]
    bot.handle(ME, None, "", "list")
    bot.handle(ME, None, "", f"alert:{aid}")
    assert ids(last(wa)) == ["now", "pause", "delete"]
    bot.handle(ME, None, "", "pause")
    assert db.list_alerts(ME)[0]["active"] is False
    bot.handle(ME, None, "", "list")
    bot.handle(ME, None, "", f"alert:{aid}")
    bot.handle(ME, None, "", "delete")
    assert db.list_alerts(ME) == []


# ---------- lectura de cada buscador (textos reales vistos en GitHub, dic. 2026) ----------

Q = Query("BUE", "MIA", date(2027, 3, 10), date(2027, 3, 20), adults=2)


def test_google_lee_etiquetas_y_filtra_directos():
    labels = ["Desde 1597 dólares estadounidenses ida y vuelta en total. Vuelo con 1 escala con LATAM.",
              "Desde 1766 dólares estadounidenses ida y vuelta en total. Vuelo directo con American Airlines.",
              "Desde 1399 dólares estadounidenses ida y vuelta en total. 1 escala con Copa."]
    res = parse_google(labels, "", Q)
    assert [r.total for r in res] == [1399, 1597, 1766]
    assert [r.note for r in res] == ["Copa", "LATAM", "American Airlines"]
    direct = Query("BUE", "MIA", date(2027, 3, 10), date(2027, 3, 20), adults=2, direct_only=True)
    assert [(r.total, r.direct) for r in parse_google(labels, "", direct)] == [(1766, True)]


def test_google_sin_etiquetas_usa_texto():
    text = "Resultados de búsqueda Se encontraron 8 resultados. Recomendado Más económicos desde USD 1,399 Vuelos"
    assert [r.total for r in parse_google([], text, Q)] == [1399]


def test_kayak_panel_de_escalas():
    text = ("Filtrar vuelos 288 de 300 vuelos Escalas Directo $ 1.160.593 1 escala $ 1.277.130 "
            "2 escalas o más $ 1.125.173 Aeropuertos")
    res = parse_kayak(text, Q)
    assert [(r.total, r.direct) for r in res] == [(1125173 * 2, False), (1160593 * 2, True), (1277130 * 2, False)]
    assert res[0].estimated and res[0].currency == "ARS"
    direct = Query("BUE", "MIA", date(2027, 3, 10), date(2027, 3, 20), adults=2, direct_only=True)
    assert [r.total for r in parse_kayak(text, direct)] == [1160593 * 2]


def test_aerolineas_precio_mas_bajo():
    text = "BUE - MIA mié. - 10/03 sáb. - 20/03 ARS 1.112.876 ARS 833.181 ARS 1.166.964"
    res = parse_aerolineas(text, Q)
    assert [(r.total, r.currency) for r in res] == [(833181 * 2, "ARS"), (1112876 * 2, "ARS")]


def test_secret_flying_exige_origen():
    class F:
        def get(self, url):
            return (FIX / "secretflying.xml").read_text()
    items = posts.secret_flying(F())
    miami = [p for p in items if posts.matches(p, ["miami"], ["buenos aires"])]
    assert [p.price for p in miami] == [480]


# ---------- revisión programada ----------

class FakeFetcher:
    def get(self, url):
        if "promociones" in url:
            return (FIX / "feed.xml").read_text()
        return (FIX / "secretflying.xml").read_text()

    def close(self):
        pass


def fake_engines(monkeypatch, prices):
    """prices: {'google': 1399, 'kayak': [2000, 2100], ...} en USD totales."""
    def make(name):
        def engine(q, f):
            vals = prices.get(name)
            if vals is None:
                return []
            vals = vals if isinstance(vals, list) else [vals]
            return [Quote(name.title(), v, "USD", f"https://{name}/x", q.depart, q.ret, True) for v in vals]
        return engine
    monkeypatch.setattr(checker, "ENGINES", {n: make(n) for n in ["google", "kayak", "aerolineas"]})


def run(db, wa, **kw):
    return checker.run(db, wa, FakeFetcher(), today=TODAY, **kw)


def test_resumen_aunque_no_haya_ofertas(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot, destino="madrid", presupuesto="1000 dolares")
    fake_engines(monkeypatch, {"google": 2400, "kayak": 2600})
    wa.outbox.clear()
    assert run(db, wa) == 1
    [m] = wa.outbox
    txt = m["text"]["body"]
    assert "🔎 *Revisé tu alerta a Madrid*" in txt and "US$ 2.400 total — Google" in txt
    assert "Sigo buscando" in txt and "cada 30 minutos" in txt


def test_oferta_dentro_del_presupuesto(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot, presupuesto="2500 dolares")
    fake_engines(monkeypatch, {"google": 2300, "kayak": 2700})
    wa.outbox.clear()
    run(db, wa)
    txt = wa.outbox[0]["text"]["body"]
    # Secret Flying Buenos Aires → Miami US$ 480 x 3 personas = 1440 y Google 2300 entran en el presupuesto
    assert "🎉" in txt and "1. ≈ US$ 1.440 total · Secret Flying" in txt and "2. US$ 2.300 total — Google" in txt
    # sólo hay 2 dentro del presupuesto: completa hasta 3 con la más barata de las otras
    assert "un poco arriba de tu presupuesto:\n3. US$ 2.700 total — Kayak" in txt


def test_respeta_frecuencia_y_no_repite_publicaciones(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot)
    fake_engines(monkeypatch, {"google": 2300})
    run(db, wa)
    wa.outbox.clear()
    assert run(db, wa) == 0                  # no pasaron 30 minutos
    later = int(__import__("time").time()) + 31 * 60
    run(db, wa, now=later)
    assert "Secret Flying" not in wa.outbox[-1]["text"]["body"]   # ya se avisó antes


def test_rota_fechas_en_rangos_de_meses(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot, fechas="marzo", estadia="7")
    seen = []

    def spy(q, f):
        seen.append((q.depart, q.ret))
        return []
    monkeypatch.setattr(checker, "ENGINES", {"google": spy})
    run(db, wa)
    assert seen == [(date(2027, 3, 1), date(2027, 3, 8)), (date(2027, 3, 8), date(2027, 3, 15))]
    seen.clear()
    run(db, wa, now=int(__import__("time").time()) + 31 * 60)
    assert seen[0][0] == date(2027, 3, 15)


def test_plantillas_fuera_de_24h(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot, destino="madrid", presupuesto="1000 dolares")
    fake_engines(monkeypatch, {"google": 2400})
    wa.outbox.clear()
    later = int(__import__("time").time()) + 2 * 86400
    run(db, wa, now=later)
    [m] = wa.outbox
    assert m["template"]["name"] == "resumen_alerta"
    params = [p["text"] for p in m["template"]["components"][0]["parameters"]]
    assert params[0] == "Madrid" and "US$ 2.400" in params[1]
    bot.handle(ME, None, "ver")
    assert "Revisé tu alerta" in body(last(wa))


def test_plantilla_de_oferta_fuera_de_24h(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot)
    fake_engines(monkeypatch, {"google": 2000})
    wa.outbox.clear()
    run(db, wa, now=int(__import__("time").time()) + 2 * 86400)
    m = wa.outbox[0]
    assert m["template"]["name"] == "alerta_vuelo"
    assert [p["text"] for p in m["template"]["components"][0]["parameters"]][:3] == \
        ["Miami", "US$ 2.000 en total", "Google"]


def test_tope_en_pesos_convierte(env, monkeypatch):
    db, wa, bot = env
    monkeypatch.setenv("USD_ARS", "1500")
    checker._RATE.clear()
    crear_alerta(bot, destino="madrid", presupuesto="$3.000.000")   # ≈ US$ 2.000
    fake_engines(monkeypatch, {"google": 1900})
    wa.outbox.clear()
    run(db, wa)
    assert "🎉" in wa.outbox[0]["text"]["body"] and "$ 2.850.000 total" in wa.outbox[0]["text"]["body"]
    checker._RATE.clear()


def test_alerta_vencida_se_pausa(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot, fechas="del 10 al 20 de diciembre")
    fake_engines(monkeypatch, {})
    wa.outbox.clear()
    checker.run(db, wa, FakeFetcher(), today=date(2026, 12, 25))
    assert db.list_alerts(ME)[0]["active"] is False
    assert "terminó" in wa.outbox[0]["text"]["body"]


def test_no_marca_revisada_si_falla_whatsapp(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot)
    fake_engines(monkeypatch, {"google": 2000})

    def boom(*a, **k):
        raise WhatsAppError(131047, "x")
    monkeypatch.setattr(wa, "text", boom)
    assert run(db, wa) == 0


# ---------- reloj: /cron ----------

class Resp:
    def __init__(self, code):
        self.status_code, self.text = code, ""


def test_cron_lanza_busqueda_solo_si_toca(env, monkeypatch):
    db, wa, bot = env
    monkeypatch.setenv("GH_REPO", "pazrussell/vuelos-bot")
    monkeypatch.setenv("GH_DISPATCH_TOKEN", "tok")
    calls = []
    post = lambda url, **kw: calls.append(url) or Resp(204)
    assert dispatch_if_due(db, post=post) == {"due": 0, "dispatched": False}
    crear_alerta(bot)
    assert dispatch_if_due(db, post=post)["dispatched"] is True
    assert calls == ["https://api.github.com/repos/pazrussell/vuelos-bot/actions/workflows/vuelos.yml/dispatches"]
    assert dispatch_if_due(db, post=post)["dispatched"] is False   # ya hay una búsqueda en curso


def test_cron_pide_clave(env, monkeypatch):
    db, wa, _ = env
    monkeypatch.setenv("CRON_KEY", "clave")
    client = create_app(db, wa).test_client()
    assert client.get("/cron").status_code == 403
    assert client.get("/cron?key=mal").status_code == 403
    assert client.get("/cron?key=clave").json == {"due": 0, "dispatched": False}


# ---------- webhook ----------

def webhook_payload(msg):
    return {"entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": ME, "profile": {"name": "Paz"}}], "messages": [msg]}}]}]}


def test_webhook_verificacion(env, monkeypatch):
    db, wa, _ = env
    monkeypatch.setenv("WA_VERIFY_TOKEN", "secreto")
    client = create_app(db, wa).test_client()
    ok = client.get("/webhook?hub.mode=subscribe&hub.verify_token=secreto&hub.challenge=123")
    assert ok.status_code == 200 and ok.data == b"123"
    assert client.get("/webhook?hub.mode=subscribe&hub.verify_token=mal&hub.challenge=1").status_code == 403


def test_webhook_mensajes_firma_y_duplicados(env, monkeypatch):
    db, wa, _ = env
    monkeypatch.setenv("WA_APP_SECRET", "s3cr3t")
    client = create_app(db, wa).test_client()
    raw = json.dumps(webhook_payload({"id": "wamid.1", "from": ME, "type": "text", "text": {"body": "hola"}})).encode()
    sig = "sha256=" + hmac.new(b"s3cr3t", raw, hashlib.sha256).hexdigest()
    assert client.post("/webhook", data=raw, content_type="application/json").status_code == 403
    for _ in range(2):
        client.post("/webhook", data=raw, content_type="application/json", headers={"X-Hub-Signature-256": sig})
    assert len(wa.outbox) == 1 and "Hola, Paz" in body(wa.outbox[0])


# ---------- novedades: 3 opciones, equipaje, búsqueda inmediata ----------

def test_al_menos_6_opciones_en_el_resumen(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot, destino="roma", presupuesto="1000 dolares")
    fake_engines(monkeypatch, {"google": [2400, 2550, 2800, 2900], "kayak": [2600, 3100, 3300]})
    wa.outbox.clear()
    run(db, wa)
    txt = wa.outbox[0]["text"]["body"]
    # días exactos = una búsqueda con 7 precios: los muestra todos (más de 6)
    assert all(f"\n{i}. " in txt for i in range(1, 8)) and "\n8. " not in txt
    assert "solo me dieron" not in txt


def test_oferta_completa_hasta_6_con_las_que_se_pasan(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot, destino="roma", fechas="del 10 al 20 de marzo", presupuesto="2500 dolares")
    fake_engines(monkeypatch, {"google": [2300, 2600, 2700], "kayak": [2450, 2800, 2900, 3000]})
    wa.outbox.clear()
    run(db, wa)
    txt = wa.outbox[0]["text"]["body"]
    assert "1. US$ 2.300" in txt and "2. US$ 2.450" in txt
    assert "un poco arriba de tu presupuesto:\n3. US$ 2.600" in txt and "6. US$ 2.900" in txt
    assert "\n7. " not in txt


def test_avisa_si_los_sitios_dieron_menos_de_3(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot, destino="roma", presupuesto="1000 dolares")
    fake_engines(monkeypatch, {"google": 2400})
    wa.outbox.clear()
    run(db, wa)
    assert "solo me dieron 1 opción" in wa.outbox[0]["text"]["body"]


def test_equipaje_en_kayak_y_aviso_de_tarifa_basica(env, monkeypatch):
    from bot.search import kayak_url
    q = Query("BUE", "MIA", date(2027, 3, 10), date(2027, 3, 20), adults=2, luggage="both")
    assert kayak_url(q).endswith("?sort=price_a&fs=cfc=1;bfc=1")
    assert "fs=" not in kayak_url(Query("BUE", "MIA", date(2027, 3, 10), None))
    db, wa, bot = env
    crear_alerta(bot, destino="madrid", presupuesto="1000 dolares", equipaje="lug:checked")
    fake_engines(monkeypatch, {"google": [2400, 2500, 2600]})
    wa.outbox.clear()
    run(db, wa)
    txt = wa.outbox[0]["text"]["body"]
    assert "· sin equipaje" in txt and "pueden sumar" in txt and "Valija despachada" in txt


def test_busca_apenas_se_confirma_la_alerta(env):
    db, wa, bot = env
    calls = []
    bot.search_now = lambda: calls.append(1) or True
    crear_alerta(bot)
    assert calls == [1]
    assert any("Ya empecé a buscar" in body(m) for m in wa.outbox)
    assert db.due_alerts()  # todavía no se revisó: el buscador la va a tomar ya


def test_buscar_ahora_desde_mis_alertas(env):
    db, wa, bot = env
    crear_alerta(bot)
    aid = db.list_alerts(ME)[0]["id"]
    db.mark_checked(aid, int(__import__("time").time()), 0)
    assert not db.due_alerts()
    calls = []
    bot.search_now = lambda: calls.append(1) or True
    bot.handle(ME, None, "", "list")
    bot.handle(ME, None, "", f"alert:{aid}")
    bot.handle(ME, None, "", "now")
    assert calls == [1] and db.due_alerts()
    assert any("Buscando" in body(m) for m in wa.outbox)


def test_busqueda_inmediata_no_espera_el_intervalo(env, monkeypatch):
    db, wa, bot = env
    monkeypatch.setenv("GH_REPO", "pazrussell/vuelos-bot")
    monkeypatch.setenv("GH_DISPATCH_TOKEN", "tok")
    crear_alerta(bot)
    post = lambda url, **kw: Resp(204)
    assert dispatch_if_due(db, post=post)["dispatched"] is True
    assert dispatch_if_due(db, post=post)["dispatched"] is False
    assert dispatch_if_due(db, post=post, force=True)["dispatched"] is True
