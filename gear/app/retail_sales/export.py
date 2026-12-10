# gear/app/retail_sales/export.py
"""Отчёт по розничным продажам в Excel: сводка, месяцы, выбранная группировка, строки."""
from __future__ import annotations

import io
from datetime import datetime

import pandas as pd

from .config import COLORS, GROUPINGS


def _cols(level: str) -> list[tuple[str, str, str, int]]:
    head = {
        "model": [("article_invoice", "Модель", "text", 14), ("name", "Наименование", "wrap", 46)],
        "sku": [("article", "Артикул", "text", 14), ("size", "Размер", "text", 8),
                ("name", "Наименование", "wrap", 44)],
        "check": [("doc_number", "Чек", "text", 16), ("d", "Дата", "date", 11)],
        "day": [("d", "Дата", "date", 11)],
        "month": [("month", "Месяц", "month", 10)],
    }[level]
    return head + [
        ("qty", "Продано, шт", "int", 11), ("qty_ret", "Возвращено, шт", "int", 11),
        ("sale", "Продажи без НДС", "money", 15), ("ret", "Возвраты без НДС", "money", 15),
        ("rev", "Выручка нетто без НДС", "money", 15), ("rev_vat", "Выручка с НДС", "money", 15),
        ("vat", "НДС", "money", 13), ("cogs", "Себестоимость", "money", 15),
        ("profit", "Валовая прибыль", "money", 15), ("margin", "Маржа, %", "pct", 9),
        ("share", "Доля выручки, %", "pct", 9), ("disc", "Скидки", "money", 13),
        ("checks", "Чеков", "int", 8), ("last", "Последняя продажа", "date", 12),
    ]


def build(x: pd.DataFrame, k: dict, months: pd.DataFrame, grouped: pd.DataFrame, level: str,
          meta: dict) -> bytes:
    import xlsxwriter

    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"nan_inf_to_errors": True, "remove_timezone": True})
    base = {"font_name": "Arial", "font_size": 9, "valign": "top"}
    line = {"bottom": 1, "bottom_color": "#E5E7EB"}
    F = lambda **o: wb.add_format({**base, **o})
    f = {
        "title": F(font_size=15, bold=True, font_color=COLORS["dark"]),
        "sub": F(font_color=COLORS["muted"]),
        "hdr": F(bold=True, font_color="#FFFFFF", bg_color=COLORS["accent"], text_wrap=True, align="center",
                 valign="vcenter", border=1, border_color=COLORS["accent"]),
        "text": F(**line), "wrap": F(**line, text_wrap=True),
        "int": F(**line, num_format="# ##0"), "money": F(**line, num_format="# ##0"),
        "pct": F(**line, num_format="0.0"), "date": F(**line, num_format="dd.mm.yyyy", align="center"),
        "month": F(**line, num_format="mm.yyyy", align="center"),
        "kl": F(bold=True, font_color=COLORS["muted"], **line),
        "kv": F(bold=True, font_size=11, num_format="# ##0", **line),
        "kp": F(bold=True, font_size=11, num_format="0.0\" %\"", **line),
        "tot_l": F(bold=True, top=1), "tot": F(bold=True, top=1, num_format="# ##0"),
    }
    cur = meta["currency"]
    sub = (f"{meta['company']} · {meta['period']} · суммы в {cur}, без НДС · "
           f"сформировано {datetime.now():%d.%m.%Y %H:%M}")

    ws = wb.add_worksheet("Сводка")
    ws.hide_gridlines(2)
    ws.set_column(0, 0, 34)
    ws.set_column(1, 1, 18)
    ws.write(0, 0, "Розничные продажи", f["title"])
    ws.write(1, 0, sub, f["sub"])
    rows = [("Выручка нетто без НДС (продажи − возвраты)", k["rev"], "kv"),
            ("Выручка нетто с НДС", k["rev_vat"], "kv"), ("НДС", k["vat"], "kv"), ("Продажи", k["sale"], "kv"),
            ("Возвраты", k["ret"], "kv"), ("Возвраты, % от продаж", k["ret_pct"], "kp"),
            ("Себестоимость", k["cogs"], "kv"), ("Валовая прибыль", k["profit"], "kv"),
            ("Валовая маржа, %", k["margin"], "kp"), ("Чеков", k["checks"], "kv"),
            ("Средний чек (с НДС)", k["avg_check"], "kv"), ("Товаров в чеке, шт", k["upt"], "kp"),
            ("Продано нетто, шт", k["qty"], "kv"), ("Скидки и бонусы", k["disc"], "kv"),
            ("Скидки, % от цены", k["disc_pct"], "kp")]
    for i, (lbl, v, fmt) in enumerate(rows, start=3):
        ws.write(i, 0, lbl, f["kl"])
        if v is None or pd.isna(v):
            ws.write_blank(i, 1, None, f[fmt])
        else:
            ws.write_number(i, 1, float(v), f[fmt])

    def table(name, title, cols, df, total=True, freeze=1):
        cols = [c for c in cols if c[0] in df.columns]
        ws = wb.add_worksheet(name)
        ws.write(0, 0, title, f["title"])
        ws.write(1, 0, sub, f["sub"])
        r0 = 3
        for j, (_k, h, _t, w) in enumerate(cols):
            ws.write(r0, j, h, f["hdr"])
            ws.set_column(j, j, w)
        ws.set_row(r0, 32)
        for i, row in enumerate(df[[c[0] for c in cols]].itertuples(index=False), start=r0 + 1):
            for j, ((_k, _h, t, _w), v) in enumerate(zip(cols, row)):
                if v is None or (not isinstance(v, str) and pd.isna(v)):
                    ws.write_blank(i, j, None, f["text"])
                elif t in ("date", "month"):
                    ws.write_datetime(i, j, pd.Timestamp(v).to_pydatetime(), f[t])
                elif t in ("int", "money", "pct"):
                    ws.write_number(i, j, float(v), f[t])
                else:
                    ws.write(i, j, str(v), f[t])
        last = r0 + len(df)
        if total and len(df):
            ws.write(last + 1, 0, "Итого", f["tot_l"])
            for j, (key, _h, t, _w) in enumerate(cols):
                if t in ("int", "money") and key not in ("checks",):
                    ws.write_number(last + 1, j, float(df[key].sum()), f["tot"])
        ws.autofilter(r0, 0, max(last, r0), len(cols) - 1)
        ws.freeze_panes(r0 + 1, freeze)

    mcols = [("month", "Месяц", "month", 10), ("sale", "Продажи без НДС", "money", 15),
             ("ret", "Возвраты без НДС", "money", 15), ("ret_pct", "Возвраты, %", "pct", 10),
             ("rev", "Выручка нетто без НДС", "money", 15), ("rev_vat", "Выручка с НДС", "money", 15),
             ("vat", "НДС", "money", 13), ("cogs", "Себестоимость", "money", 15),
             ("profit", "Валовая прибыль", "money", 15), ("margin", "Маржа, %", "pct", 9),
             ("checks", "Чеков", "int", 9), ("qty", "Продано, шт", "int", 11),
             ("qty_ret", "Возвращено, шт", "int", 11)]
    table("По месяцам", "По месяцам", mcols, months)
    lname = dict((g["value"], g["label"]) for g in GROUPINGS)[level]
    table(lname[:31], f"По группировке: {lname}", _cols(level), grouped, freeze=2)

    rcols = [("d", "Дата", "date", 11), ("doc_number", "Документ", "text", 15), ("kind_ru", "Вид", "text", 9),
             ("article_invoice", "Модель", "text", 12), ("article", "Артикул", "text", 13),
             ("size", "Размер", "text", 8), ("name", "Наименование", "wrap", 44), ("qty_s", "Кол-во", "int", 8),
             ("rev", "Выручка без НДС", "money", 14), ("cogs", "Себестоимость", "money", 14),
             ("profit", "Валовая прибыль", "money", 14), ("disc", "Скидка", "money", 11)]
    r = x.assign(kind_ru=x["is_sale"].map({True: "продажа", False: "возврат"}),
                 qty_s=x["qty_sale"] - x["qty_ret"]).sort_values(["d", "doc_number"])
    table("Строки", "Все строки за период", rcols, r, freeze=2)
    wb.close()
    return buf.getvalue()
