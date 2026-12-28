# ts_bot/plans.py
"""Планы продаж по компании: на месяц и на неделю (выручка без НДС). Хранятся в настройках бота."""
from __future__ import annotations

import calendar
import io
import re
from datetime import date, datetime, timedelta

from . import store

COMPANIES = {"am": "Армения"}            # код → название; новые компании добавятся сюда
DEFAULT = "am"


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _f(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def set_month(co: str, m: date, amount: float | None) -> None:
    store.kv_set(f"plan:{co}:{m:%Y-%m}", "" if not amount else str(amount))


def set_week(co: str, mon: date, amount: float | None, gm_pct: float | None = None) -> None:
    store.kv_set(f"wplan:{co}:{mon:%Y-%m-%d}", "" if not amount else str(amount))
    store.kv_set(f"wgm:{co}:{mon:%Y-%m-%d}", "" if gm_pct is None else str(gm_pct))


def week(co: str, d: date) -> float | None:
    return _f(store.kv_get(f"wplan:{co}:{monday(d):%Y-%m-%d}"))


def week_gm(co: str, d: date) -> float | None:
    return _f(store.kv_get(f"wgm:{co}:{monday(d):%Y-%m-%d}"))


def month_manual(co: str, m: date) -> float | None:
    v = _f(store.kv_get(f"plan:{co}:{m:%Y-%m}"))
    if v is None and co == DEFAULT:                      # планы, введённые до разделения по компаниям
        v = _f(store.kv_get(f"plan:{m:%Y-%m}"))
    return v


def month_from_weeks(co: str, m: date) -> float | None:
    """План месяца из недельных: неделя на стыке месяцев делится по дням."""
    dim = calendar.monthrange(m.year, m.month)[1]
    total, found = 0.0, False
    for i in range(dim):
        d = m.replace(day=1) + timedelta(days=i)
        w = week(co, d)
        if w:
            total += w / 7
            found = True
    return total if found else None


def month(co: str, m: date) -> tuple[float | None, str]:
    """План месяца и откуда он: «месяц» (введён вручную) или «недели» (сумма недельных)."""
    v = month_manual(co, m)
    if v:
        return v, "месяц"
    v = month_from_weeks(co, m)
    return (v, "недели") if v else (None, "")


def to_date(co: str, d: date) -> float | None:
    """План с 1-го числа по день d включительно (по недельным — по дням, по месячному — пропорционально)."""
    m = d.replace(day=1)
    if month_manual(co, m):
        dim = calendar.monthrange(d.year, d.month)[1]
        return month_manual(co, m) * d.day / dim
    total, found = 0.0, False
    for i in range(d.day):
        w = week(co, m + timedelta(days=i))
        if w:
            total += w / 7
            found = True
    return total if found else None


def parse_amount(text: str) -> float | None:
    """«45 млн», «45,5 млн», «800 тыс», «52 000 000» → число."""
    t = text.lower().replace(" ", "").replace("\u00a0", "").replace(",", ".")
    mult = 1e6 if "млн" in t else 1e3 if "тыс" in t else 1
    num = re.sub(r"[^0-9.]", "", t)
    try:
        return float(num) * mult
    except ValueError:
        return None


def parse_line(text: str, today: date) -> tuple[str, date, float] | None:
    """«12.2026 32 млн» → месяц; «28.12 7 млн» или «28.12.2026 7 млн» → неделя, в которую входит дата."""
    t = text.strip()
    m = re.match(r"^(\d{1,2})[./](\d{4})\s+(.+)$", t)
    if m and 1 <= int(m.group(1)) <= 12:
        amt = parse_amount(m.group(3))
        return ("month", date(int(m.group(2)), int(m.group(1)), 1), amt) if amt is not None else None
    m = re.match(r"^(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\s+(.+)$", t)
    if m:
        y = m.group(3)
        yy = (int(y) + 2000 if len(y) == 2 else int(y)) if y else today.year
        try:
            d = date(yy, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
        amt = parse_amount(m.group(4))
        return ("week", monday(d), amt) if amt is not None else None
    return None


def load_file(co: str, data: bytes) -> list[tuple[date, float, float | None]]:
    """Файл «Розница по неделям»: лист «по неделям ереван», таблица ПЛАН — диапазон недели и «Продажи без НДС»."""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    ws = next((w for w in wb.worksheets if "ереван" in w.title.lower()), wb.worksheets[0])
    rows = list(ws.iter_rows(values_only=True))
    hdr_i = next((i for i, r in enumerate(rows[:15])
                  if any(isinstance(v, str) and v.strip().lower() == "диапазон" for v in r)), None)
    if hdr_i is None:
        raise ValueError("не нашла строку заголовков с колонкой «Диапазон»")
    hdr = [str(v or "").strip().lower() for v in rows[hdr_i]]
    c_rng = hdr.index("диапазон")
    c_rev = next((i for i, h in enumerate(hdr) if i > c_rng and "без ндс" in h), None)
    c_gm = next((i for i, h in enumerate(hdr) if i > c_rng and "%" in h and "gm" in h), None)
    if c_rev is None:
        raise ValueError("не нашла колонку «Продажи без НДС»")
    out, seen = [], set()
    for r in rows[hdr_i + 1:]:
        rng, rev = r[c_rng] if c_rng < len(r) else None, r[c_rev] if c_rev < len(r) else None
        if not isinstance(rng, str) or not isinstance(rev, (int, float)) or rev <= 0:
            continue
        mm = re.match(r"\s*(\d{2}\.\d{2}\.\d{4})", rng)
        if not mm:
            continue
        d = datetime.strptime(mm.group(1), "%d.%m.%Y").date()
        if monday(d) in seen:                     # ниже в листе бывают повторы — берём первую таблицу
            continue
        seen.add(monday(d))
        gm = r[c_gm] if c_gm is not None and c_gm < len(r) and isinstance(r[c_gm], (int, float)) else None
        out.append((monday(d), float(rev), float(gm) * 100 if gm is not None and gm <= 1 else gm))
    for mon, rev, gm in out:
        set_week(co, mon, rev, gm)
    return out


MONTHS_RU = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
             "ноябрь", "декабрь"]


def load_months(co: str, data: bytes) -> list[tuple[date, float]]:
    """Лист «План по месяцам» нашего шаблона: месяц и «План без НДС»; пустые строки пропускаются."""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    ws = next((w for w in wb.worksheets if "месяц" in w.title.lower()), None)
    if ws is None:
        return []
    rows = list(ws.iter_rows(values_only=True))
    hdr_i = next((i for i, r in enumerate(rows[:15])
                  if any(isinstance(v, str) and v.strip().lower() == "месяц" for v in r)), None)
    if hdr_i is None:
        return []
    hdr = [str(v or "").strip().lower() for v in rows[hdr_i]]
    c_m = hdr.index("месяц")
    c_p = next((i for i, h in enumerate(hdr) if "план" in h), None)
    if c_p is None:
        return []
    out = []
    for r in rows[hdr_i + 1:]:
        lab, val = r[c_m] if c_m < len(r) else None, r[c_p] if c_p < len(r) else None
        if not isinstance(lab, str) or not isinstance(val, (int, float)) or val <= 0:
            continue
        mm = re.match(r"\s*([а-яё]+)\s+(\d{4})", lab.lower())
        if not mm or mm.group(1) not in MONTHS_RU:
            continue
        m0 = date(int(mm.group(2)), MONTHS_RU.index(mm.group(1)) + 1, 1)
        set_month(co, m0, float(val))
        out.append((m0, float(val)))
    return out
