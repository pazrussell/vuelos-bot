import hashlib
import hmac
import json
from pathlib import Path

import pytest

from bot import checker
from bot.conversation import Bot, parse_budget
from bot.db import DB
from bot.destinations import lookup
from bot.models import Deal
from bot.sources import despegar, promociones_aereas
from bot.web import create_app
from bot.whatsapp import WhatsApp

FIX = Path(__file__).parent / "fixtures"
ME = "5491112345678"


@pytest.fixture
def env(tmp_path):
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


def crear_alerta(bot, wa, dest="floripa", price="300 dolares", kind="type:flights", freq="freq:6"):
    bot.handle(ME, "Juan Pérez", "hola")
    bot.handle(ME, None, "", "new")
    bot.handle(ME, None, dest)
    bot.handle(ME, None, "", "orig:BUE")
    bot.handle(ME, None, price)
    bot.handle(ME, None, "", kind)
    bot.handle(ME, None, "", freq)
    bot.handle(ME, None, "", "confirm")


# ---------- piezas sueltas ----------

def test_destinos():
    assert lookup("Floripa").code == "FLN"
    assert lookup("quiero ir a madrid").code == "MAD"
    assert lookup("bari").code == "BRC"
    assert lookup("Río de Janeiro").code == "RIO"
    assert lookup("XYZ").code == "XYZ"       # IATA desconocido se acepta
    assert lookup("asdfgh") is None


@pytest.mark.parametrize("text,expected", [
    ("700", ("USD", 700)), ("usd 1200", ("USD", 1200)), ("1.200 dólares", ("USD", 1200)),
    ("$900.000", ("ARS", 900000)), ("900 mil pesos", ("ARS", 900000)), ("850000", ("ARS", 850000)),
    ("no sé", None),
])
def test_presupuesto(text, expected):
    assert parse_budget(text) == expected


# ---------- conversación ----------

def test_saludo_muestra_menu(env):
    db, wa, bot = env
    bot.handle(ME, "Juan Pérez", "Hola!")
    assert "Hola, Juan" in body(last(wa))
    assert ids(last(wa)) == ["new", "list", "help"]


def test_alta_completa(env):
    db, wa, bot = env
    crear_alerta(bot, wa)
    [a] = db.list_alerts(ME)
    assert (a["origin"], a["destination"], a["max_price"], a["currency"], a["trip_type"], a["frequency_hours"]) == \
        ("BUE", "FLN", 300, "USD", "flights", 6)
    textos = [body(m) for m in wa.outbox]
    assert any("Revisá tu alerta" in t and "Florianopolis" in t for t in textos)
    assert any("quedó activa" in t for t in textos)
    assert db.get_user(ME)["state"] == "menu"


def test_destino_desconocido_vuelve_a_preguntar(env):
    db, wa, bot = env
    bot.handle(ME, None, "", "new")
    bot.handle(ME, None, "asdfgh")
    assert "No encontré" in body(last(wa))
    assert db.get_user(ME)["state"] == "ask_dest"


def test_origen_escrito_a_mano(env):
    db, wa, bot = env
    bot.handle(ME, None, "", "new")
    bot.handle(ME, None, "madrid")
    bot.handle(ME, None, "", "orig:other")
    bot.handle(ME, None, "salta")
    assert db.get_user(ME)["draft"]["origin"] == "SLA"
    assert db.get_user(ME)["state"] == "ask_price"


def test_cancelar_en_el_medio(env):
    db, wa, bot = env
    bot.handle(ME, None, "", "new")
    bot.handle(ME, None, "madrid")
    bot.handle(ME, None, "cancelar")
    assert db.get_user(ME)["state"] == "menu" and not db.list_alerts(ME)


def test_mis_alertas_pausar_y_borrar(env):
    db, wa, bot = env
    crear_alerta(bot, wa)
    aid = db.list_alerts(ME)[0]["id"]
    bot.handle(ME, None, "", "list")
    assert ids(last(wa)) == [f"alert:{aid}"]
    bot.handle(ME, None, "", f"alert:{aid}")
    assert ids(last(wa)) == ["pause", "delete", "menu"]
    bot.handle(ME, None, "", "pause")
    assert db.list_alerts(ME)[0]["active"] is False
    bot.handle(ME, None, "", "list")
    bot.handle(ME, None, "", f"alert:{aid}")
    assert ids(last(wa))[0] == "resume"
    bot.handle(ME, None, "", "delete")
    assert db.list_alerts(ME) == []


# ---------- revisión programada ----------

class FakeFetcher:
    def __init__(self, pages):
        self.pages = pages

    def get(self, url):
        return self.pages.get(url, "")

    get_html = get

    def browser_text(self, url, **_):
        return self.pages.get(url, "")


def fake_pages():
    feed = (FIX / "feed.xml").read_text()
    miami = (FIX / "despegar_mia.html").read_text()
    from bot.models import Watch
    return {
        promociones_aereas.FEED_URL: feed,
        despegar.route_url(Watch(name="Miami", destination="MIA", destination_name="Miami")): miami,
    }


def test_checker_aviso_con_texto_dentro_de_24h(env, monkeypatch):
    monkeypatch.setenv("USD_ARS", "1500")
    db, wa, bot = env
    crear_alerta(bot, wa, dest="miami", price="750 dolares")
    wa.outbox.clear()
    assert checker.run(db, wa, FakeFetcher(fake_pages())) == 1
    [m] = wa.outbox
    assert m["type"] == "text" and "US$ 697 — Despegar" in m["text"]["body"]
    # misma oferta en la siguiente corrida: no repite
    db.mark_checked(db.list_alerts(ME)[0]["id"], 0)
    wa.outbox.clear()
    assert checker.run(db, wa, FakeFetcher(fake_pages())) == 0


def test_checker_usa_plantilla_fuera_de_24h_y_ver_muestra_detalle(env):
    db, wa, bot = env
    crear_alerta(bot, wa, dest="miami", price="750 dolares")
    wa.outbox.clear()
    later = int(__import__("time").time()) + 2 * 86400
    checker.run(db, wa, FakeFetcher(fake_pages()), now=later)
    [m] = wa.outbox
    assert m["type"] == "template" and m["template"]["name"] == "alerta_vuelo"
    params = [p["text"] for p in m["template"]["components"][0]["parameters"]]
    assert params[0] == "Miami" and params[1].startswith("US$ 697") and params[2] == "Despegar"
    bot.handle(ME, None, "VER")
    assert "Ofertas encontradas" in body(last(wa))


def test_checker_filtra_paquetes_y_respeta_frecuencia(env):
    db, wa, bot = env
    crear_alerta(bot, wa, dest="recife", price="600 dolares", kind="type:flights")
    wa.outbox.clear()
    assert checker.run(db, wa, FakeFetcher(fake_pages())) == 0   # el post de Recife es un paquete
    db.delete_alert(db.list_alerts(ME)[0]["id"])
    crear_alerta(bot, wa, dest="recife", price="600 dolares", kind="type:packages")
    wa.outbox.clear()
    assert checker.run(db, wa, FakeFetcher(fake_pages())) == 1
    assert checker.run(db, wa, FakeFetcher(fake_pages())) == 0   # todavía no pasaron 6 h
    assert db.due_alerts() == []


def test_checker_no_marca_enviado_si_falla_whatsapp(env, monkeypatch):
    db, wa, bot = env
    crear_alerta(bot, wa, dest="miami", price="750 dolares")
    from bot.whatsapp import WhatsAppError

    def boom(*a, **k):
        raise WhatsAppError(131047, "fuera de ventana")
    monkeypatch.setattr(wa, "text", boom)
    assert checker.run(db, wa, FakeFetcher(fake_pages())) == 0
    assert db.get_sent(db.list_alerts(ME)[0]["id"], "Despegar|Miami|route") is None


def test_precio_sube_y_vuelve_a_bajar(env):
    db, wa, bot = env
    crear_alerta(bot, wa, dest="miami", price="750 dolares")
    alert = db.list_alerts(ME)[0]
    d = lambda p: Deal("Despegar", "Miami", "t", "u", price=p, currency="USD")
    for price, expected in [(720, True), (720, False), (690, True), (800, False), (740, True)]:
        send, op = checker.evaluate(db, alert, d(price))
        checker.apply(db, alert["id"], op)
        assert send is expected, price


# ---------- webhook ----------

def webhook_payload(msg):
    return {"entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": ME, "profile": {"name": "Juan"}}], "messages": [msg]}}]}]}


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
    for _ in range(2):  # Meta reenvía: se procesa una sola vez
        r = client.post("/webhook", data=raw, content_type="application/json",
                        headers={"X-Hub-Signature-256": sig})
        assert r.status_code == 200
    assert len(wa.outbox) == 1 and "Hola, Juan" in body(wa.outbox[0])

    raw2 = json.dumps(webhook_payload({"id": "wamid.2", "from": ME, "type": "interactive",
                                       "interactive": {"type": "button_reply",
                                                       "button_reply": {"id": "new", "title": "Nueva"}}})).encode()
    sig2 = "sha256=" + hmac.new(b"s3cr3t", raw2, hashlib.sha256).hexdigest()
    client.post("/webhook", data=raw2, content_type="application/json", headers={"X-Hub-Signature-256": sig2})
    assert "¿A dónde querés viajar?" in body(last(wa))


def test_tope_en_pesos_con_oferta_en_dolares(env, monkeypatch):
    db, wa, bot = env
    monkeypatch.setenv("USD_ARS", "1500")
    checker._RATE.clear()
    crear_alerta(bot, wa, dest="miami", price="$1.000.000")      # ≈ US$ 667
    alert = db.list_alerts(ME)[0]
    cara = Deal("Despegar", "Miami", "t", "u", price=697, currency="USD")      # $1.045.500
    barata = Deal("Despegar", "Miami", "t", "u", price=650, currency="USD")    # $975.000
    assert checker.evaluate(db, alert, cara)[0] is False
    assert checker.evaluate(db, alert, barata)[0] is True
    checker._RATE.clear()
