# payroll/parsers/ru_zup.py
"""РФ: два отчёта 1С:ЗУП за месяц — «Расчётная ведомость» (Т-51) и «Проверка расчёта взносов».

Разбор граф — общий с командой zup_payroll (gear/management/commands/zup_payroll.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from .am_wchess import PayrollFileError


def _zup():
    from gear.management.commands import zup_payroll
    return zup_payroll


def _head_text(path: Path, rows: int = 15) -> str:
    return " ".join(str(v) for r in list(_zup()._rows(path))[:rows] for v in r if v not in (None, ""))


def kind(path: Path) -> str | None:
    """'ved' | 'vzn' | None."""
    if Path(path).suffix.lower() != ".xlsx":
        return None
    try:
        t = _head_text(Path(path)).upper()
    except Exception:
        return None
    if "РАСЧЕТНАЯ ВЕДОМОСТЬ" in t or "Т-51" in t or "Т‑51" in t:
        return "ved"
    if "ВЗНОС" in t and ("ПРОВЕРКА РАСЧЕТА" in t or "АНАЛИЗ" in t or "ПЕРИОД ФОРМИРОВАНИЯ" in t):
        return "vzn"
    return None


def period_of(path: Path, k: str) -> date | None:
    z = _zup()
    if k == "ved":
        p = z.ved_period(path)
        return date(p[0].year, p[0].month, 1) if p else None
    for r in list(z._rows(path))[:12]:
        for v in r:
            m = z._month_from_text(v) if v not in (None, "") else None
            if m:
                return m
    return None


@dataclass
class Row:
    name: str
    tab_no: str
    position: str
    money: dict = field(default_factory=dict)
    items: dict = field(default_factory=dict)


def _d(v) -> Decimal:
    return Decimal(str(round(float(v or 0), 2)))


def parse(ved: Path, vzn: Path | None) -> tuple[date, list[Row], list[str]]:
    z = _zup()
    rows, _total, warn = z.parse_vedomost(ved)
    period = period_of(ved, "ved")
    if period is None:
        raise PayrollFileError(f"{ved.name}: не найден отчётный период")
    contrib, w2 = (z.parse_vznosy(vzn) if vzn else ([], ["нет отчёта «Взносы» — взносы работодателя = 0"]))
    warn += w2
    return period, *assemble(rows, contrib, warn)


def assemble(rows: list[dict], contrib: list[dict], warn: list[str] | None = None) -> tuple[list[Row], list[str]]:
    """Строки ведомости + взносы по сотрудникам → строки к записи (общая часть для файлов и parquet)."""
    z = _zup()
    warn = list(warn or [])

    full_by_key: dict[str, set] = {}
    for x in contrib:
        if x["full_name"]:
            full_by_key.setdefault(z.short_key(x["full_name"]), set()).add(z.norm_name(x["full_name"]))

    emp: dict[str, dict] = {}                       # ФИО → {"main": .., "ns": .., sections}
    for x in contrib:
        if not x["amount"]:
            continue
        who = z.norm_name(x["full_name"]) if x["full_name"] else ""
        e = emp.setdefault(who, {"main": 0.0, "ns": 0.0, "items": {}})
        part = "ns" if re.search(r"несч", x["section"] or "", re.I) else "main"
        e[part] += x["amount"]
        e["items"][f"Взносы: {x['section']}"] = e["items"].get(f"Взносы: {x['section']}", 0) + x["amount"]

    out, used = [], set()
    for r in rows:
        cand = full_by_key.get(z.short_key(r["name_short"]), set())
        full = next(iter(cand)) if len(cand) == 1 else None
        if len(cand) > 1:
            warn.append(f"«{r['name_short']}» — несколько ФИО во взносах: " + ", ".join(sorted(cand)))
        name = (full.title() if full else r["name_short"])
        e = emp.get(full) if full and full not in used else None
        if e:
            used.add(full)
        items = {k: float(r[k]) for k in z.MONEY if r.get(k) and r.get(k) == r.get(k)}
        if e:
            items.update(e["items"])
        out.append(Row(name=name, tab_no=r["tab_no"], position=r["position"], items=items, money={
            "accrued": _d(r["accrued_total"]), "base": _d(r["accrued_time"]), "hourly": _d(r["accrued_piece"]),
            "other": _d(r["accrued_other"]) + _d(r["other_income"]), "income_tax": _d(r["ndfl"]),
            "withheld_other": _d(r["withheld_other"]), "to_pay": _d(r["to_pay"]),
            "employer": _d(e["main"] + e["ns"]) if e else Decimal(0), "employer_ns": _d(e["ns"]) if e else Decimal(0),
        }))
    for who, e in emp.items():                      # взносы без строки в ведомости
        if who in used:
            continue
        nm = who.title() if who else "Без разбивки по сотрудникам"
        out.append(Row(name=nm, tab_no="", position="", items=e["items"], money={
            "accrued": Decimal(0), "employer": _d(e["main"] + e["ns"]), "employer_ns": _d(e["ns"])}))
        if who:
            warn.append(f"«{nm}» есть во взносах, но нет в ведомости — взносы учтены отдельной строкой")
    return out, warn
