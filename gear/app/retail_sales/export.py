# gear/app/retail_sales/export.py
"""Отчёт по розничным продажам в Excel — в оформлении управленческого пакета."""
from __future__ import annotations

import io
from datetime import datetime

import pandas as pd

from .config import GROUPINGS

FMT_DATE, FMT_MONTH, FMT_INT = "DD.MM.YYYY", "MM.YYYY", "#,##0"
ROWS_LIMIT = 20_000          # больше — лист «Строки» не строим: файл собирался бы минутами


def _head(level: str) -> list[tuple[str, str, str]]:
    return {
        "model": [("article_invoice", "Модель", "text"), ("name", "Наименование", "text")],
        "sku": [("article", "Артикул", "text"), ("size", "Размер", "text"), ("name", "Наименование", "text")],
        "check": [("doc_number", "Чек", "text"), ("d", "Дата", "date")],
        "day": [("d", "Дата", "date")],
        "week": [("week_label", "Неделя (пн–вс)", "text"), ("week_no", "№ недели", "text")],
        "month": [("month", "Месяц", "month")],
    }[level]


BODY = [
    ("qty", "Продано, шт", "qty"), ("qty_ret", "Возвращено, шт", "qty"),
    ("sale", "Продажи без НДС", "money"), ("ret", "Возвраты без НДС", "money"),
    ("rev", "Выручка нетто без НДС", "money"), ("rev_vat", "Выручка с НДС", "money"), ("vat", "НДС", "money"),
    ("cogs", "Себестоимость", "money"), ("profit", "Валовая прибыль", "money"), ("margin", "Маржа, %", "pct"),
    ("share", "Доля выручки, %", "pct"), ("disc", "Скидки и бонусы", "money"), ("checks", "Чеков", "int"),
    ("last", "Последняя продажа", "date"),
]

MONTH_COLS = [
    ("month", "Месяц", "month"), ("sale", "Продажи без НДС", "money"), ("ret", "Возвраты без НДС", "money"),
    ("ret_pct", "Возвраты, %", "pct"), ("rev", "Выручка нетто без НДС", "money"),
    ("rev_vat", "Выручка с НДС", "money"), ("vat", "НДС", "money"), ("cogs", "Себестоимость", "money"),
    ("profit", "Валовая прибыль", "money"), ("margin", "Маржа, %", "pct"), ("checks", "Чеков", "int"),
    ("qty", "Продано, шт", "qty"), ("qty_ret", "Возвращено, шт", "qty"),
]

WEEK_COLS = [
    ("week_label", "Неделя (пн–вс)", "text"), ("week_no", "№ недели", "text"),
    ("days", "Дней с продажами", "int"), ("rev", "Выручка нетто без НДС", "money"),
    ("rev_vat", "Выручка с НДС", "money"), ("vat", "НДС", "money"), ("wow", "К прошлой неделе, %", "pct"),
    ("cogs", "Себестоимость", "money"), ("profit", "Валовая прибыль", "money"), ("margin", "Маржа, %", "pct"),
    ("checks", "Чеков", "int"), ("avg_check", "Средний чек с НДС", "money"), ("qty", "Продано, шт", "qty"),
    ("qty_ret", "Возвращено, шт", "qty"), ("ret", "Возвраты без НДС", "money"),
]

ROW_COLS = [
    ("d", "Дата", "date"), ("doc_number", "Документ", "text"), ("kind_ru", "Вид", "text"),
    ("article_invoice", "Модель", "text"), ("article", "Артикул", "text"), ("size", "Размер", "text"),
    ("name", "Наименование", "text"), ("qty_s", "Кол-во, шт", "qty"), ("rev", "Выручка без НДС", "money"),
    ("gross", "Выручка с НДС", "money"), ("cogs", "Себестоимость", "money"),
    ("profit", "Валовая прибыль", "money"), ("disc", "Скидка", "money"),
]


def _fmt(mp, kind):
    return {"money": mp.FMT_MONEY, "qty": mp.FMT_QTY, "pct": mp.FMT_PCT, "int": FMT_INT,
            "date": FMT_DATE, "month": FMT_MONTH}.get(kind)


def _rows(df: pd.DataFrame, cols) -> list[list]:
    out = []
    for rec in df[[c[0] for c in cols]].itertuples(index=False):
        row = []
        for (_k, _h, kind), v in zip(cols, rec):
            if v is None or (not isinstance(v, str) and pd.isna(v)):
                row.append(None)
            elif kind in ("date", "month"):
                row.append(pd.Timestamp(v).to_pydatetime())
            elif kind in ("money", "qty", "pct", "int"):
                row.append(float(v))
            else:
                row.append(str(v))
        out.append(row)
    return out


def _table(wb, mp, name, title, subtitle, cols, df, freeze=1):
    from gear.app.daily_sales.assistant.excel import _write_table
    cols = [c for c in cols if c[0] in df.columns]
    ws = wb.create_sheet(name[:31])
    formats = {i: _fmt(mp, kind) for i, (_k, _h, kind) in enumerate(cols) if _fmt(mp, kind)}
    _write_table(ws, mp, title, subtitle, f"Строк: {len(df):,}".replace(",", " "), [c[1] for c in cols],
                 _rows(df, cols), totals=True, freeze_cols=freeze, col_formats=formats, header_max=16)
    return ws


def _summary(wb, mp, k: dict, subtitle: str, cur: str):
    from openpyxl.styles import Alignment, Font
    ws = wb.active
    ws.title = "Сводка"
    mp.sheet_setup(ws, landscape=False)
    mp.title_band(ws, "Розничные продажи", subtitle, 4, extra=f"Суммы в {cur}", show_back=False)
    ws.column_dimensions["A"].width = 2
    ws.column_dimensions["B"].width = 44
    ws.column_dimensions["C"].width = 22
    f_sec = Font(name=mp.FONT, size=9, bold=True, color="FFFFFF")
    f_lbl = Font(name=mp.FONT, size=9, color=mp.TEXT)
    f_val = Font(name=mp.FONT, size=10, bold=True, color=mp.TEXT)
    blocks = [
        ("ВЫРУЧКА", [("Выручка нетто без НДС (продажи − возвраты)", k["rev"], mp.FMT_MONEY),
                     ("Выручка нетто с НДС", k["rev_vat"], mp.FMT_MONEY),
                     ("НДС", k["vat"], mp.FMT_MONEY),
                     ("Продажи без НДС", k["sale"], mp.FMT_MONEY),
                     ("Возвраты без НДС", k["ret"], mp.FMT_MONEY),
                     ("Возвраты, % от продаж", k["ret_pct"], mp.FMT_PCT)]),
        ("ПРИБЫЛЬНОСТЬ", [("Себестоимость", k["cogs"], mp.FMT_MONEY),
                          ("Валовая прибыль", k["profit"], mp.FMT_MONEY),
                          ("Валовая маржа, %", k["margin"], mp.FMT_PCT),
                          ("Скидки и бонусы", k["disc"], mp.FMT_MONEY),
                          ("Скидки, % от цены", k["disc_pct"], mp.FMT_PCT)]),
        ("ПОКУПАТЕЛИ", [("Чеков", k["checks"], FMT_INT),
                        ("Средний чек с НДС", k["avg_check"], mp.FMT_MONEY),
                        ("Товаров в чеке, шт", k["upt"], "#,##0.0"),
                        ("Продано нетто, шт", k["qty"], mp.FMT_QTY)]),
    ]
    r = 7
    for title, items in blocks:
        for col in (2, 3):
            mp.write(ws, r, col, title if col == 2 else None, font=f_sec, fillc=mp.NAVY, align="left", indent=1)
        ws.row_dimensions[r].height = 20
        r += 1
        for lbl, v, fmt in items:
            mp.write(ws, r, 2, lbl, font=f_lbl, border=mp.B_BOTTOM, align="left", indent=1)
            c = mp.write(ws, r, 3, None if v is None or pd.isna(v) else float(v), font=f_val, fmt=fmt,
                         border=mp.B_BOTTOM)
            c.alignment = Alignment(horizontal="right", vertical="center")
            ws.row_dimensions[r].height = 18
            r += 1
        r += 1


def build(x: pd.DataFrame, k: dict, months: pd.DataFrame, grouped: pd.DataFrame, level: str,
          meta: dict, weeks: pd.DataFrame | None = None) -> bytes:
    from openpyxl import Workbook
    from gear.management.commands import mp

    cur = meta["currency"]
    sub = f"{meta['company']} · {meta['period']} · сформировано {datetime.now():%d.%m.%Y %H:%M}"
    wb = Workbook()
    _summary(wb, mp, k, sub, cur)
    if len(x) > ROWS_LIMIT:
        from openpyxl.styles import Font
        ws = wb["Сводка"]
        c = ws.cell(row=ws.max_row + 2, column=2,
                    value=f"Строк за период {len(x):,} — лист «Строки» не включён (только до {ROWS_LIMIT:,}). "
                          f"Для построчной выгрузки выберите период короче.".replace(",", " "))
        c.font = Font(name=mp.FONT, size=9, italic=True, color=mp.MUTED)
    _table(wb, mp, "По месяцам", "По месяцам", f"{sub} · {cur}", MONTH_COLS, months)
    if weeks is not None:
        _table(wb, mp, "По неделям", "По неделям (понедельник — воскресенье)", f"{sub} · {cur}", WEEK_COLS, weeks)
    lname = dict((g["value"], g["label"]) for g in GROUPINGS)[level]
    if not (level == "week" and weeks is not None) and level != "month":   # недели и месяцы — уже есть свои листы
        _table(wb, mp, lname, f"Детализация: {lname}", f"{sub} · {cur}", _head(level) + BODY, grouped,
               freeze=len(_head(level)))
    if len(x) <= ROWS_LIMIT:
        rows = x.assign(kind_ru=x["is_sale"].map({True: "продажа", False: "возврат"}),
                        qty_s=x["qty_sale"] - x["qty_ret"]).sort_values(["d", "doc_number"])
        _table(wb, mp, "Строки", "Все строки за период", f"{sub} · {cur}", ROW_COLS, rows, freeze=2)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
