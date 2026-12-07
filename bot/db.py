"""Base de datos (Postgres en producción, SQLite en pruebas)."""
from __future__ import annotations

import json
import os
import time

from sqlalchemy import (Boolean, Column, Integer, MetaData, String, Table, Text,
                        create_engine, delete, insert, select, update)

metadata = MetaData()

users = Table(
    "users", metadata,
    Column("wa_id", String(32), primary_key=True),
    Column("name", String(120)),
    Column("state", String(30)),
    Column("draft", Text),            # datos de la alerta que se está armando (JSON)
    Column("pending", Text),          # detalle de ofertas para mandar cuando responda "ver"
    Column("last_inbound_at", Integer),
    Column("created_at", Integer),
)

alerts = Table(
    "alerts", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("wa_id", String(32), index=True, nullable=False),
    Column("origin", String(3), nullable=False),
    Column("origin_name", String(80), nullable=False),
    Column("destination", String(3), nullable=False),
    Column("destination_name", String(80), nullable=False),
    Column("keywords", Text, nullable=False),     # JSON
    Column("max_price", Integer, nullable=False),
    Column("currency", String(3), nullable=False),
    Column("trip_type", String(10), nullable=False),  # flights | both | packages
    Column("frequency_hours", Integer, nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    Column("last_checked_at", Integer, nullable=False, default=0),
    Column("created_at", Integer, nullable=False),
)

sent = Table(
    "sent", metadata,
    Column("alert_id", Integer, primary_key=True),
    Column("key", String(500), primary_key=True),
    Column("price", Integer),
    Column("currency", String(3)),
    Column("sent_at", Integer),
)

processed = Table(
    "processed_messages", metadata,
    Column("id", String(200), primary_key=True),
    Column("at", Integer),
)

MAX_ALERTS = 10


def _url(url: str) -> str:
    # Neon/Render dan "postgres://" o "postgresql://"; SQLAlchemy necesita el driver.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


class DB:
    def __init__(self, url: str | None = None):
        url = _url(url or os.environ["DATABASE_URL"])
        self.engine = create_engine(url, pool_pre_ping=True, future=True)
        metadata.create_all(self.engine)

    # --- usuarios y conversación ---
    def get_user(self, wa_id: str) -> dict | None:
        with self.engine.connect() as c:
            row = c.execute(select(users).where(users.c.wa_id == wa_id)).mappings().first()
        if not row:
            return None
        u = dict(row)
        u["draft"] = json.loads(u["draft"] or "{}")
        return u

    def touch_user(self, wa_id: str, name: str | None) -> dict:
        now = int(time.time())
        with self.engine.begin() as c:
            if c.execute(select(users.c.wa_id).where(users.c.wa_id == wa_id)).first():
                values = {"last_inbound_at": now}
                if name:
                    values["name"] = name
                c.execute(update(users).where(users.c.wa_id == wa_id).values(**values))
            else:
                c.execute(insert(users).values(wa_id=wa_id, name=name, state="menu", draft="{}",
                                               last_inbound_at=now, created_at=now))
        return self.get_user(wa_id)

    def set_state(self, wa_id: str, state: str, draft: dict | None = None) -> None:
        values = {"state": state}
        if draft is not None:
            values["draft"] = json.dumps(draft, ensure_ascii=False)
        with self.engine.begin() as c:
            c.execute(update(users).where(users.c.wa_id == wa_id).values(**values))

    def set_pending(self, wa_id: str, text: str | None) -> None:
        with self.engine.begin() as c:
            c.execute(update(users).where(users.c.wa_id == wa_id).values(pending=text))

    def pop_pending(self, wa_id: str) -> str | None:
        u = self.get_user(wa_id)
        if u and u["pending"]:
            self.set_pending(wa_id, None)
            return u["pending"]
        return None

    def mark_processed(self, message_id: str) -> bool:
        """True si el mensaje es nuevo. Meta a veces reenvía el mismo webhook."""
        with self.engine.begin() as c:
            if c.execute(select(processed.c.id).where(processed.c.id == message_id)).first():
                return False
            c.execute(insert(processed).values(id=message_id, at=int(time.time())))
            c.execute(delete(processed).where(processed.c.at < int(time.time()) - 7 * 86400))
        return True

    # --- alertas ---
    def add_alert(self, wa_id: str, d: dict) -> int:
        with self.engine.begin() as c:
            r = c.execute(insert(alerts).values(
                wa_id=wa_id, origin=d["origin"], origin_name=d["origin_name"],
                destination=d["destination"], destination_name=d["destination_name"],
                keywords=json.dumps(d["keywords"], ensure_ascii=False), max_price=d["max_price"],
                currency=d["currency"], trip_type=d["trip_type"], frequency_hours=d["frequency_hours"],
                active=True, last_checked_at=0, created_at=int(time.time())))
            return r.inserted_primary_key[0]

    def _rows(self, query) -> list[dict]:
        with self.engine.connect() as c:
            rows = [dict(r) for r in c.execute(query).mappings()]
        for r in rows:
            r["keywords"] = json.loads(r["keywords"])
        return rows

    def list_alerts(self, wa_id: str) -> list[dict]:
        return self._rows(select(alerts).where(alerts.c.wa_id == wa_id).order_by(alerts.c.id))

    def get_alert(self, wa_id: str, alert_id: int) -> dict | None:
        rows = self._rows(select(alerts).where(alerts.c.wa_id == wa_id, alerts.c.id == alert_id))
        return rows[0] if rows else None

    def set_active(self, alert_id: int, active: bool) -> None:
        with self.engine.begin() as c:
            c.execute(update(alerts).where(alerts.c.id == alert_id).values(active=active))

    def delete_alert(self, alert_id: int) -> None:
        with self.engine.begin() as c:
            c.execute(delete(alerts).where(alerts.c.id == alert_id))
            c.execute(delete(sent).where(sent.c.alert_id == alert_id))

    def due_alerts(self, now: int | None = None) -> list[dict]:
        now = now or int(time.time())
        rows = self._rows(select(alerts).where(alerts.c.active.is_(True)))
        # margen de 10 min para que "cada 3 horas" no se saltee por segundos de diferencia
        return [a for a in rows if a["last_checked_at"] + a["frequency_hours"] * 3600 - 600 <= now]

    def mark_checked(self, alert_id: int, now: int | None = None) -> None:
        with self.engine.begin() as c:
            c.execute(update(alerts).where(alerts.c.id == alert_id)
                      .values(last_checked_at=now or int(time.time())))

    # --- anti-duplicados ---
    def get_sent(self, alert_id: int, key: str) -> dict | None:
        with self.engine.connect() as c:
            row = c.execute(select(sent).where(sent.c.alert_id == alert_id, sent.c.key == key)).mappings().first()
        return dict(row) if row else None

    def put_sent(self, alert_id: int, key: str, price: int | None, currency: str | None) -> None:
        with self.engine.begin() as c:
            c.execute(delete(sent).where(sent.c.alert_id == alert_id, sent.c.key == key))
            c.execute(insert(sent).values(alert_id=alert_id, key=key, price=price,
                                          currency=currency, sent_at=int(time.time())))

    def drop_sent(self, alert_id: int, key: str) -> None:
        with self.engine.begin() as c:
            c.execute(delete(sent).where(sent.c.alert_id == alert_id, sent.c.key == key))
