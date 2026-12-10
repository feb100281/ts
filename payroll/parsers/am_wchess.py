# payroll/parsers/am_wchess.py
"""Армения: «Расчетная ведомость (шахматка)» из 1С (.xls/.xlsx).

Графы между «Номер социальной карты» и «Итого предоставлено» — начисления, между
«Итого предоставлено» и «Итого удержано» — удержания и выплаты. Состав граф меняется
от месяца к месяцу, поэтому графы раскладываются по ключевым словам заголовка.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

TITLE = "Расчетная ведомость (шахматка)"
INFO = ("К выплате", "Պարտք ամսվա սկզբում", "начис. в предыдущем")      # не входят в «Итого предоставлено»
EMPLOYER = ("Գործատուի կողմից",)                                          # платит работодатель сверх начисления

ACCRUAL_GROUPS = [            # (поле, признаки в заголовке)
    ("base", ("Штат", "Հաստիք")),
    ("vacation", ("Отпускные",)),
    ("sick", ("Пособие", "нетрудоспособ")),
    ("final", ("Окончательный расчет",)),
    ("other", ("прочая доплата", "Այլ հավելում")),
    ("hourly", ("Ժամավճար", "Գիշերային", "Տոնական")),
]
WITHHELD_GROUPS = [
    ("pension", ("пенсионный",)),
    ("stamp", ("Гербовый",)),
    ("income_tax", ("Подоходный",)),
    ("insurance", ("Страховой", "Առողջա")),
    ("paid", ("Оплаченная",)),
    ("withheld_other", ("Պարտք",)),            # долг на начало месяца
]


class PayrollFileError(Exception):
    pass


@dataclass
class Row:
    department: str
    tab_no: str
    name: str
    position: str
    contract_type: str
    social_card: str
    money: dict = field(default_factory=dict)
    items: dict = field(default_factory=dict)


@dataclass
class Sheet:
    period: date
    rows: list
    total: dict
    warnings: list


def _num(v) -> Decimal:
    if v in (None, ""):
        return Decimal(0)
    if isinstance(v, (int, float)):
        return Decimal(str(round(float(v), 2)))
    s = str(v).replace("\xa0", "").replace(" ", "").replace(",", ".")
    try:
        return Decimal(s)
    except Exception:
        return Decimal(0)


def _text(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _cells(path: Path) -> list[list]:
    if path.suffix.lower() == ".xls":
        import xlrd
        sh = xlrd.open_workbook(str(path)).sheet_by_index(0)
        return [sh.row_values(i) for i in range(sh.nrows)]
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    out = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    wb.close()
    return out


def is_wchess(path: Path) -> bool:
    try:
        rows = _cells(Path(path))
    except Exception:
        return False
    return any(TITLE.lower() in _text(c).lower() for r in rows[:3] for c in r)


def _group(header: str, groups) -> str | None:
    h = header.lower()
    for key, signs in groups:
        if any(s.lower() in h for s in signs):
            return key
    return None


def parse(path) -> Sheet:
    path = Path(path)
    rows = _cells(path)
    title = " ".join(_text(c) for c in rows[0]) if rows else ""
    m = re.search(r"(\d{2})/(\d{2})/(\d{2,4})\s*-\s*(\d{2})/(\d{2})/(\d{2,4})", title)
    if TITLE.lower() not in title.lower() or not m:
        raise PayrollFileError("это не «Расчетная ведомость (шахматка)» или в шапке нет периода")
    y = int(m.group(3))
    period = date(y + 2000 if y < 100 else y, int(m.group(2)), 1)

    hi = next((i for i, r in enumerate(rows[:10]) if "Наименование" in [_text(c) for c in r]), None)
    if hi is None:
        raise PayrollFileError("не найдена строка заголовков")
    head = [_text(c) for c in rows[hi]]
    try:
        i_card, i_acc, i_wh = (head.index("Номер социальной карты"), head.index("Итого предоставлено"),
                               head.index("Итого удержано"))
    except ValueError as e:
        raise PayrollFileError(f"нет обязательной графы: {e}") from e
    col = {h: i for i, h in enumerate(head)}
    i_topay = col.get("К выплате")

    acc_cols, wh_cols, emp_cols, warn = [], [], [], []
    for i in range(i_card + 1, i_acc):
        h = head[i]
        if not h or any(s in h for s in INFO):
            continue
        g = _group(h, ACCRUAL_GROUPS)
        if g is None:
            g = "other"
            warn.append(f"графа «{h}» не распознана — учтена как прочая доплата")
        acc_cols.append((i, g))
    for i in range(i_acc + 1, i_wh):
        h = head[i]
        if not h:
            continue
        if any(s in h for s in EMPLOYER):
            emp_cols.append(i)
            continue
        g = _group(h, WITHHELD_GROUPS)
        if g is None:
            g = "withheld_other"
            warn.append(f"графа удержаний «{h}» не распознана — учтена как прочее удержание")
        wh_cols.append((i, g))

    out, total = [], {}
    for r in rows[hi + 1:]:
        r = list(r) + [None] * (len(head) - len(r))
        first = _text(r[0])
        if first.lower().startswith("итого"):
            total = {"accrued": _num(r[i_acc]), "withheld": _num(r[i_wh])}
            continue
        name = _text(r[col["Наименование"]])
        if not name:
            continue
        money = {k: Decimal(0) for k, _ in ACCRUAL_GROUPS + WITHHELD_GROUPS}
        money.update(withheld_other=Decimal(0), employer=Decimal(0))
        for i, g in acc_cols + wh_cols:
            money[g] += _num(r[i])
        for i in emp_cols:
            money["employer"] += _num(r[i])
        money["accrued"] = _num(r[i_acc])
        money["to_pay"] = _num(r[i_topay]) if i_topay is not None else Decimal(0)
        got = sum(_num(r[i]) for i, _ in acc_cols)
        if abs(got - money["accrued"]) > 1:
            warn.append(f"{name}: сумма начислений по графам {got} ≠ «Итого предоставлено» {money['accrued']}")
        items = {head[i]: float(_num(r[i])) for i in range(i_card + 1, len(head))
                 if head[i] and _num(r[i]) != 0}
        out.append(Row(
            department=first, tab_no=_text(r[col.get("Табельный номер", 1)]), name=name,
            position=_text(r[col.get("Должность", 3)]), contract_type=_text(r[col.get("Тип договора", 4)]),
            social_card=_text(r[i_card]), money=money, items=items))

    if total:
        s = sum(x.money["accrued"] for x in out)
        if abs(s - total["accrued"]) > 1:
            warn.append(f"сумма начислений по сотрудникам {s:,.0f} ≠ строке «Итого» {total['accrued']:,.0f}")
    else:
        warn.append("нет строки «Итого» — сверка итога пропущена")
    if not out:
        raise PayrollFileError("в ведомости нет сотрудников")
    return Sheet(period=period, rows=out, total=total, warnings=warn)
