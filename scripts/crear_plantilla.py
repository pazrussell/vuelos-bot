"""Crea en Meta la plantilla 'alerta_vuelo' que el bot usa para avisarte
cuando pasaron más de 24 h desde tu último mensaje.

Uso (una sola vez):
    WA_TOKEN=... WA_WABA_ID=... python scripts/crear_plantilla.py
"""
import os
import sys

import requests

VERSION = os.getenv("GRAPH_VERSION") or "v23.0"
TEXT = ("✈️ Encontré una oferta para tu alerta a {{1}}: {{2}} en {{3}}. "
        "Mirala acá: {{4}} . Respondé VER para ver todas las ofertas o MENU para administrar tus alertas.")

body = {
    "name": os.getenv("WA_TEMPLATE", "alerta_vuelo"),
    "language": os.getenv("WA_TEMPLATE_LANG", "es_AR"),
    "category": "UTILITY",
    "components": [{
        "type": "BODY",
        "text": TEXT,
        "example": {"body_text": [["Madrid", "US$ 890", "Despegar",
                                   "https://www.despegar.com.ar/vuelos/bue/mad/vuelos-a-madrid-desde-buenos+aires"]]},
    }],
}

r = requests.post(
    f"https://graph.facebook.com/{VERSION}/{os.environ['WA_WABA_ID']}/message_templates",
    headers={"Authorization": f"Bearer {os.environ['WA_TOKEN']}"}, json=body, timeout=30)
print(r.status_code, r.text)
sys.exit(0 if r.ok else 1)
