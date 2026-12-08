"""Interpreta fechas escritas en castellano: un mes, un rango de meses o un rango de días.

Ejemplos que entiende:
    "marzo", "marzo 2027", "de marzo a mayo", "entre enero y febrero",
    "del 10 al 20 de marzo", "10/3 al 20/3", "10/03/2027 - 25/03/2027",
    "15 de marzo", "15/3", "del 28 de febrero al 5 de marzo", "cualquier fecha"
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

from .prices import normalize

MONTHS = {
    "enero": 1, "ene": 1, "febrero": 2, "feb": 2, "marzo": 3, "mar": 3, "abril": 4, "abr": 4,
    "mayo": 5, "may": 5, "junio": 6, "jun": 6, "julio": 7, "jul": 7, "agosto": 8, "ago": 8,
    "septiembre": 9, "setiembre": 9, "sep": 9, "set": 9, "octubre": 10, "oct": 10,
    "noviembre": 11, "nov": 11, "diciembre": 12, "dic": 12,
}
MONTH_NAMES = ["", "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
               "septiembre", "octubre", "noviembre", "diciembre"]
_MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))


@dataclass
class DateRange:
    start: date
    end: date
    exact_days: bool  # True si la persona dio días concretos (no meses enteros)

    def label(self) -> str:
        if not self.exact_days:
            if (self.start.year, self.start.month) == (self.end.year, self.end.month):
                return f"{MONTH_NAMES[self.start.month]} {self.start.year}"
            y = f" {self.end.year}" if self.start.year == self.end.year else f" {self.start.year}"
            return (f"{MONTH_NAMES[self.start.month]}{'' if self.start.year == self.end.year else y} "
                    f"a {MONTH_NAMES[self.end.month]} {self.end.year}")
        if self.start == self.end:
            return self.start.strftime("%d/%m/%Y")
        return f"{self.start.strftime('%d/%m/%Y')} al {self.end.strftime('%d/%m/%Y')}"


def _year_for(month: int, today: date, day: int = 1) -> int:
    """Próxima vez que llega ese mes (o ese día)."""
    if (month, day) < (today.month, today.day if day != 1 else 1):
        return today.year + 1
    return today.year


def _last_day(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def _mk(d: int, m: int, y: int | None, today: date) -> date | None:
    if y is not None and y < 100:
        y += 2000
    y = y or _year_for(m, today, d)
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_dates(text: str, today: date | None = None) -> DateRange | None:
    today = today or date.today()
    t = normalize(text).replace("º", "")
    t = re.sub(r"\s+", " ", t).strip(" .!?")

    if any(w in t for w in ("cualquier", "flexible", "lo antes posible", "cuando sea", "me da igual")):
        return DateRange(today + timedelta(days=7), today + timedelta(days=180), False)

    # 1) Fechas numéricas: 10/3, 10/03/2027, 10-3-27
    nums = re.findall(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", t)
    if nums:
        ds = [_mk(int(d), int(m), int(y) if y else None, today) for d, m, y in nums[:2]]
        if None in ds:
            return None
        start, end = ds[0], ds[-1]
        if end < start:  # "28/12 al 5/1" cruza de año
            end = end.replace(year=end.year + 1)
        return _valid(DateRange(start, end, True), today)

    # 2) Días con nombre de mes: "del 10 al 20 de marzo", "10 de marzo al 5 de abril", "15 de marzo"
    day_month = re.findall(rf"\b(\d{{1,2}})(?: de)? ({_MONTH_RE})\b(?: (?:de |del )?(\d{{4}}))?", t)
    if day_month:
        if len(day_month) >= 2:
            (d1, m1, y1), (d2, m2, y2) = day_month[:2]
            start = _mk(int(d1), MONTHS[m1], int(y1) if y1 else None, today)
            end = _mk(int(d2), MONTHS[m2], int(y2) if y2 else None, today)
        else:
            d2, m2, y2 = day_month[0]
            lone = re.search(rf"\b(?:del |entre el |el )?(\d{{1,2}}) (?:al|y el|y|hasta el|a) {d2}(?: de)? {m2}", t)
            end = _mk(int(d2), MONTHS[m2], int(y2) if y2 else None, today)
            start = _mk(int(lone.group(1)), MONTHS[m2], end.year if end else None, today) if lone else end
        if not start or not end:
            return None
        if end < start:
            end = end.replace(year=end.year + 1)
        return _valid(DateRange(start, end, True), today)

    # 3) Meses: "marzo", "marzo 2027", "de marzo a mayo", "entre enero y febrero de 2027"
    months = re.findall(rf"\b({_MONTH_RE})\b(?: (?:de |del )?(\d{{4}}))?", t)
    if months:
        (m1, y1) = months[0]
        (m2, y2) = months[-1]
        mm1, mm2 = MONTHS[m1], MONTHS[m2]
        year_hint = int(y2 or y1) if (y1 or y2) else None
        sy = int(y1) if y1 else (year_hint if year_hint and mm1 <= mm2 else None) or _year_for(mm1, today)
        start = date(sy, mm1, 1)
        ey = int(y2) if y2 else (sy if mm2 >= mm1 else sy + 1)
        end = _last_day(ey, mm2)
        if start < today <= end:
            start = today + timedelta(days=1)
        return _valid(DateRange(start, end, False), today)
    return None


def _valid(r: DateRange, today: date) -> DateRange | None:
    if r.end < today or (r.end - r.start).days > 366:
        return None
    if r.start <= today:
        r.start = today + timedelta(days=1)
    return r


def departure_samples(start: date, end: date, stay: int | None, step: int = 7) -> list[date]:
    """Fechas de salida para probar dentro del rango (una por semana)."""
    last = end - timedelta(days=stay or 0)
    if last < start:
        return [start]
    out, d = [], start
    while d <= last:
        out.append(d)
        d += timedelta(days=step)
    if out[-1] != last and (last - out[-1]).days >= 3:
        out.append(last)
    return out
