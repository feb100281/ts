# ts_bot/fmt.py
"""Форматирование чисел и дат для сообщений."""
from __future__ import annotations

import html
import math

MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября",
              "октября", "ноября", "декабря"]
MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
          "ноябрь", "декабрь"]
WD = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
SIGN = {"AMD": "֏", "RUB": "₽", "USD": "$", "EUR": "€", "CNY": "¥"}


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""))


def _bad(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def num(v, d: int = 0) -> str:
    if _bad(v):
        return "—"
    s = f"{v:,.{d}f}".replace(",", " ").replace(".", ",")
    return s.replace("-", "−")


def money(v, cur: str = "AMD") -> str:
    return "—" if _bad(v) else f"{num(v)} {SIGN.get(cur, cur)}"


def mln(v, cur: str = "AMD") -> str:
    """Крупно: 37,3 млн ֏."""
    if _bad(v):
        return "—"
    a = abs(v)
    s = SIGN.get(cur, cur)
    if a >= 1e6:
        return f"{num(v / 1e6, 1)} млн {s}"
    if a >= 1e4:
        return f"{num(v / 1e3, 0)} тыс {s}"
    return f"{num(v)} {s}"


def pct(v, d: int = 1) -> str:
    return "—" if _bad(v) else f"{num(v, d)}%"


def delta(v, d: int = 0) -> str:
    """▲ 12% / ▼ 5%."""
    if _bad(v):
        return ""
    if abs(v) < (0.5 if d == 0 else 0.5 / 10 ** d):
        return "≈ 0%"
    return f"{'▲' if v > 0 else '▼'} {num(abs(v), d)}%"


def pp(v) -> str:
    """Изменение в процентных пунктах."""
    if _bad(v):
        return ""
    return f"{'+' if v > 0 else '−'}{num(abs(v), 1)} п.п."


def ch(cur_v, prev_v):
    if _bad(cur_v) or _bad(prev_v) or not prev_v:
        return None
    return (cur_v - prev_v) / abs(prev_v) * 100


def day(d) -> str:
    return f"{d.day} {MONTHS_GEN[d.month - 1]}"


def dday(d) -> str:
    return f"{d:%d.%m.%Y}"


def period(a, b) -> str:
    if a == b:
        return f"{day(a)} ({WD[a.weekday()]})"
    if a.year == b.year and a.month == b.month and a.day == 1:
        return f"{a.day}–{b.day} {MONTHS_GEN[b.month - 1]}"
    if a.year != b.year:
        return f"{a:%d.%m.%Y}–{b:%d.%m.%Y}"
    return f"{a:%d.%m}–{b:%d.%m.%Y}"
