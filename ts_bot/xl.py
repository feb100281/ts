# ts_bot/xl.py
"""Excel в оформлении управленческого пакета (зелёная шапка, зебра, итоги)."""
from __future__ import annotations

import io
import re
from datetime import date, datetime

import pandas as pd

# вид колонки: money — сумма с итогом, unit — сумма без итога, pct, qty, days, date, text
FMT = {"money": None, "qty": None, "unit": "#,##0", "pct": None, "days": "#,##0", "rate": "#,##0.00"}


def _cell(v, kind):
    if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT:
        return None
    if kind == "date":
        if isinstance(v, (pd.Timestamp, datetime, date)):
            return f"{v:%d.%m.%Y}"
        return str(v)
    if kind in FMT:
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    return str(v)


def book(sheets: list[dict]) -> bytes:
    """sheets: [{name, title, subtitle, cols: [(field, header, kind)], rows: DataFrame|list[dict], totals}]."""
    from openpyxl import Workbook
    from gear.app.daily_sales.assistant.excel import _write_table
    from gear.management.commands import mp
    wb = Workbook()
    wb.remove(wb.active)
    for sh in sheets:
        title = re.sub(r"[\\/*?:\[\]]", "-", sh["name"])[:31]
        ws = wb.create_sheet(title)
        rows = sh["rows"]
        recs = rows.to_dict("records") if isinstance(rows, pd.DataFrame) else list(rows)
        cols = sh["cols"]
        data = [[_cell(r.get(f), k) for f, _, k in cols] for r in recs]
        std = {"money": mp.FMT_MONEY, "qty": mp.FMT_QTY, "pct": mp.FMT_PCT}
        fmts = {i: std.get(k) or FMT[k] for i, (_, _, k) in enumerate(cols) if k in FMT}
        _write_table(ws, mp, sh["title"], sh.get("subtitle", ""), f"Строк: {len(data):,}".replace(",", " "),
                     [h for _, h, _ in cols], data, totals=sh.get("totals", True), freeze_cols=1,
                     col_formats=fmts, header_max=16)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
