# am_bot/periods.py
"""Периоды для кнопок: код → даты."""
from __future__ import annotations

import re
from datetime import date, timedelta

from . import fmt

BUTTONS = [("d", "Вчера"), ("w", "7 дней"), ("m", "Этот месяц"), ("pm", "Прошлый месяц"),
           ("q", "3 месяца"), ("y", "12 месяцев")]


def month_start(d: date) -> date:
    return d.replace(day=1)


def prev_month(d: date) -> tuple[date, date]:
    end = month_start(d) - timedelta(days=1)
    return end.replace(day=1), end


def add_months(d: date, n: int) -> date:
    k = d.year * 12 + d.month - 1 + n
    return date(k // 12, k % 12 + 1, 1)


def resolve(code: str, last: date) -> tuple[date, date]:
    if code.startswith("c"):
        a, b = code[1:9], code[10:18]
        return date(int(a[:4]), int(a[4:6]), int(a[6:])), date(int(b[:4]), int(b[4:6]), int(b[6:]))
    if code == "d":
        return last, last
    if code == "w":
        return last - timedelta(days=6), last
    if code == "m":
        return month_start(last), last
    if code == "pm":
        return prev_month(last)
    if code == "q":
        return add_months(month_start(last), -2), last
    if code == "y":
        return add_months(month_start(last), -11), last
    return month_start(last), last


def label(code: str, a: date, b: date) -> str:
    name = dict(BUTTONS).get(code)
    if code == "d":
        return fmt.period(a, b)
    if code == "m":
        return f"{fmt.MONTHS[b.month - 1]} {b.year} (1–{b.day})"
    if code == "pm":
        return f"{fmt.MONTHS[a.month - 1]} {a.year}"
    return f"{fmt.period(a, b)}" + (f" · {name.lower()}" if name and code in ("w",) else "")


def custom_code(a: date, b: date) -> str:
    return f"c{a:%Y%m%d}-{b:%Y%m%d}"


_D = r"(\d{1,2})[.\-/](\d{1,2})(?:[.\-/](\d{2,4}))?"


def parse(text: str, today: date) -> tuple[date, date] | None:
    """«01.12–15.12», «1.12.2026 - 15.12.2026», «05.12» (один день), «ноябрь», «11.2026»."""
    t = text.strip().lower().replace("—", "-").replace("–", "-")
    for i, m in enumerate(fmt.MONTHS):
        if t.startswith(m[:3]):
            y = re.search(r"\d{4}", t)
            yy = int(y.group()) if y else (today.year if i + 1 <= today.month else today.year - 1)
            a = date(yy, i + 1, 1)
            b = (date(yy + (i == 11), (i + 1) % 12 + 1, 1) - timedelta(days=1))
            return a, b
    m = re.fullmatch(r"(\d{1,2})[.\-/](\d{4})", t)
    if m:
        mm, yy = int(m.group(1)), int(m.group(2))
        if 1 <= mm <= 12:
            a = date(yy, mm, 1)
            return a, date(yy + (mm == 12), mm % 12 + 1, 1) - timedelta(days=1)
    found = re.findall(_D, t)
    if not found:
        return None

    def mk(g):
        dd, mm, yy = int(g[0]), int(g[1]), g[2]
        y = int(yy) + 2000 if yy and len(yy) == 2 else int(yy) if yy else today.year
        return date(y, mm, dd)
    try:
        ds = [mk(g) for g in found[:2]]
    except ValueError:
        return None
    if len(ds) == 1:
        return ds[0], ds[0]
    a, b = sorted(ds)
    if not found[0][2] and found[1][2]:
        a = a.replace(year=b.year) if a.replace(year=b.year) <= b else a
    return a, b
