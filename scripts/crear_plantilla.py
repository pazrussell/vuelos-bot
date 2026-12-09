"""Crea en Meta las plantillas que el bot usa cuando pasaron más de 24 h desde tu último mensaje:
  - alerta_vuelo:   hay algo dentro del presupuesto
  - resumen_alerta: resumen de cada revisión (lo más barato que encontró)

Si una ya existe, la deja como está. Uso:
    WA_TOKEN=... WA_WABA_ID=... python scripts/crear_plantilla.py
"""
import os
import sys

import requests

VERSION = os.getenv("GRAPH_VERSION") or "v23.0"
LANG = os.getenv("WA_TEMPLATE_LANG", "es_AR")

TEMPLATES = [
    {
        "name": os.getenv("WA_TEMPLATE", "alerta_vuelo"),
        "text": ("✈️ Encontré una oferta para tu alerta a {{1}}: {{2}} en {{3}}. "
                 "Mirala acá: {{4}} . Respondé VER para ver todas las ofertas o MENU para administrar tus alertas."),
        "example": ["Madrid", "US$ 1.890 en total", "Google Flights",
                    "https://www.google.com/travel/flights"],
    },
    {
        "name": os.getenv("WA_TEMPLATE_SUMMARY", "resumen_alerta"),
        "text": ("🔎 Revisé tu alerta a {{1}}: {{2}}. "
                 "Respondé VER para ver el detalle o MENU para administrar tus alertas."),
        "example": ["Miami", "lo más barato que vi es US$ 1.450 en total en Kayak, y tu presupuesto es US$ 1.200"],
    },
]

ok = True
for t in TEMPLATES:
    body = {"name": t["name"], "language": LANG, "category": "UTILITY",
            "components": [{"type": "BODY", "text": t["text"], "example": {"body_text": [t["example"]]}}]}
    r = requests.post(f"https://graph.facebook.com/{VERSION}/{os.environ['WA_WABA_ID']}/message_templates",
                      headers={"Authorization": f"Bearer {os.environ['WA_TOKEN']}"}, json=body, timeout=30)
    # 2388024: ya existe con ese nombre · 2388026: ya existe pero Meta le cambió la categoría (p. ej. a MARKETING)
    exists = r.status_code == 400 and any(x in r.text for x in ("already exists", "ya existe", "2388024", "2388026"))
    print(t["name"], "→", "ya existía" if exists else r.status_code, r.text[:300])
    ok = ok and (r.ok or exists)
sys.exit(0 if ok else 1)
