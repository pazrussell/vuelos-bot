"""Prueba qué sitios responden desde los servidores de GitHub (diagnóstico temporal)."""
import json
import re
import sys
import traceback

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
H = {"User-Agent": UA, "Accept-Language": "es-AR,es;q=0.9"}
PRICE = re.compile(r"(US\$|U\$S|U\$D|USD|\$|ARS)\s?(\d{1,3}(?:[.,]\d{3})+|\d{2,7})")


def show(name, ok, info):
    print(f"\n=== {name}: {'OK' if ok else 'FALLA'} ===\n{info}\n", flush=True)


def prices(text):
    out = []
    for s, n in PRICE.findall(text):
        v = int(n.replace(".", "").replace(",", ""))
        out.append((s, v))
    return out


def http(name, url):
    try:
        r = requests.get(url, headers=H, timeout=30)
        p = prices(r.text)
        show(name, r.ok, f"status={r.status_code} len={len(r.text)} precios={p[:8]} title={re.search(r'<title>(.*?)</title>', r.text, re.S).group(1)[:100] if '<title>' in r.text else '-'}")
    except Exception as e:
        show(name, False, repr(e))


http("Promociones Aéreas RSS", "https://www.promociones-aereas.com.ar/feed/")
http("Despegar ruta (HTTP)", "https://www.despegar.com.ar/vuelos/bue/mia/vuelos-a-miami-desde-buenos+aires")
http("Turismocity ruta (HTTP)", "https://www.turismocity.com.ar/vuelos-baratos-de-BUE-Buenos_Aires-a-MIA-Miami")
http("Secret Flying RSS", "https://www.secretflying.com/feed/")
http("Volaré Barato / Viajala blog", "https://www.viajala.com.ar/blog/feed/")

# --- Google Flights con la librería fast-flights ---
try:
    import fast_flights as ff
    print("fast_flights version:", getattr(ff, "__version__", "?"))
    from fast_flights import FlightData, Passengers, get_flights
    for mode in ("common", "fallback"):
        try:
            res = get_flights(
                flight_data=[FlightData(date="2027-03-10", from_airport="EZE", to_airport="MIA"),
                             FlightData(date="2027-03-20", from_airport="MIA", to_airport="EZE")],
                trip="round-trip", seat="economy", passengers=Passengers(adults=2), fetch_mode=mode)
            fl = res.flights[:5]
            show(f"Google Flights fast-flights ({mode})", bool(fl),
                 f"current_price={getattr(res,'current_price',None)} vuelos={len(res.flights)}\n" +
                 "\n".join(f"  {f.name} | {f.price} | stops={f.stops} | {f.departure}->{f.arrival}" for f in fl))
        except Exception as e:
            show(f"Google Flights fast-flights ({mode})", False, repr(e)[:400])
except Exception as e:
    show("fast-flights import", False, repr(e))

# --- Sitios con navegador real ---
from playwright.sync_api import sync_playwright

PAGES = [
    ("Despegar búsqueda con fechas", "https://www.despegar.com.ar/shop/flights/results/roundtrip/BUE/MIA/2027-03-10/2027-03-20/2/0/0"),
    ("Despegar paquetes", "https://www.despegar.com.ar/trip/accommodations/results/BUE/MIA/2027-03-10/2027-03-20/2"),
    ("Turismocity ruta (navegador)", "https://www.turismocity.com.ar/vuelos-baratos-de-BUE-Buenos_Aires-a-MIA-Miami"),
    ("Turismocity búsqueda", "https://www.turismocity.com.ar/vuelos-baratos/BUE-MIA?ida=2027-03-10&vuelta=2027-03-20&adultos=2"),
    ("Google Flights (navegador)", "https://www.google.com/travel/flights?q=Flights%20to%20MIA%20from%20EZE%20on%202027-03-10%20through%202027-03-20%202%20adults&curr=USD&hl=es-419&gl=ar"),
    ("Kayak", "https://www.kayak.com.ar/flights/BUE-MIA/2027-03-10/2027-03-20/2adults?sort=price_a"),
    ("Almundo", "https://almundo.com.ar/flights/results?adults=2&date=2027-03-10,2027-03-20&from=BUE,MIA&to=MIA,BUE"),
    ("Aerolíneas Argentinas", "https://www.aerolineas.com.ar/flights-offers?adt=2&inf=0&chd=0&flexDates=false&cabinClass=Economy&flightType=ROUND_TRIP&leg=BUE-MIA-20270310&leg=MIA-BUE-20270320"),
    ("Flybondi", "https://flybondi.com/ar/search/results?adults=2&children=0&currency=ARS&departureDate=2027-03-10&fromCityCode=BUE&infants=0&returnDate=2027-03-20&toCityCode=FLN"),
    ("JetSMART", "https://jetsmart.com/ar/es/"),
    ("Skyscanner", "https://www.skyscanner.com.ar/transporte/vuelos/buea/mia/270310/270320/?adultsv2=2"),
    ("Avantrip", "https://www.avantrip.com/vuelos/"),
]

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    for name, url in PAGES:
        ctx = browser.new_context(user_agent=UA, locale="es-AR", viewport={"width": 1366, "height": 900})
        page = ctx.new_page()
        jsons = []

        def on_resp(resp):
            try:
                ct = resp.headers.get("content-type", "")
                if "json" in ct and resp.request.resource_type in ("xhr", "fetch"):
                    body = resp.text()
                    if re.search(r'"(price|amount|total|fare|precio)', body, re.I):
                        jsons.append((resp.url[:140], len(body), body[:300]))
            except Exception:
                pass
        page.on("response", on_resp)
        try:
            r = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(18000)
            text = page.inner_text("body")
            p = prices(text)
            safe = re.sub(r"\W+", "_", name)[:40]
            page.screenshot(path=f"probe_out/{safe}.png")
            info = (f"status={r.status if r else '?'} url_final={page.url[:120]}\n"
                    f"title={page.title()[:100]}\n"
                    f"precios_en_pantalla={len(p)} ejemplos={p[:10]}\n"
                    f"texto={' '.join(text.split())[:500]}\n"
                    f"json_con_precios={len(jsons)}\n" +
                    "\n".join(f"  {u} ({n} bytes) {b[:200]}" for u, n, b in jsons[:4]))
            show(name, bool(p) or bool(jsons), info)
        except Exception as e:
            show(name, False, repr(e)[:400])
        finally:
            ctx.close()
    browser.close()
