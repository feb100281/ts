# gear/app/daily_sales/cogs_control/export.py
"""Excel вкладки «Себестоимость» и колбэк кнопки."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from io import BytesIO

import pandas as pd
from dash import Input, Output, State, dcc, no_update

from .data import collect

COGS_EXPORT_BTN_ID = "cogs-export-btn"
COGS_EXPORT_DOWNLOAD_ID = "cogs-export-download"
COGS_EXPORT_LOADING_ID = "cogs-export-loading"
DEFAULT_DAYS = 30


def _d(v):
    try:
        return datetime.fromisoformat(str(v)[:10]).date() if v else None
    except ValueError:
        return None


def _rows(df, cols):
    out = []
    for r in df[[c for c, _ in cols]].itertuples(index=False):
        row = []
        for v in r:
            if v is None or v is pd.NaT or (isinstance(v, float) and pd.isna(v)):
                row.append(None)
            elif isinstance(v, pd.Timestamp):
                row.append(v.date())
            elif isinstance(v, float):
                row.append(round(v, 2))
            else:
                row.append(v.item() if hasattr(v, "item") else v)
        out.append(row)
    return out


def build_cogs_excel(date_range=None, cat_list=None, brand_list=None, gender_list=None):
    from openpyxl import Workbook
    from gear.management.commands import mp
    from ..assistant.excel import _write_table

    start = end = None
    if date_range and len(date_range) == 2:
        start, end = _d(date_range[0]), _d(date_range[1])
    if not (start and end):
        end = date.today() - timedelta(days=1)
        start = end - timedelta(days=DEFAULT_DAYS - 1)
    data = collect(start, end, cat_list, brand_list, gender_list)
    k = data["kpi"]
    sub = (f"Продажи без себестоимости {start:%d.%m.%Y} – {end:%d.%m.%Y}"
           + (f" · бренды: {', '.join(brand_list)}" if brand_list else ""))
    pct = f"{100.0 * k['no_cost'] / k['sold']:.1f}%" if k["sold"] else "—"
    extra = (f"Без с/с {k['no_cost']:,} из {k['sold']:,} продаж ({pct}); "
             f"подставлена управленческая с/с, при её отсутствии 620 ₽/шт").replace(",", " ")
    money, pctf = mp.FMT_MONEY, mp.FMT_PCT

    r_cols = [("reason", "Причина"), ("action", "Что сделать"), ("arts", "Артикулов"),
              ("units", "Без с/с, шт"), ("no_cost_revenue", "Выручка без с/с, ₽")]
    d_cols = [("d", "Дата продажи"), ("sold", "Продано, шт"), ("no_cost", "Без с/с, шт"),
              ("no_cost_pct", "Без с/с, %"),
              ("no_stock", "Не хватило приходов (есть прошлая с/с), шт"),
              ("no_income", "Нет с/с вообще, шт"), ("no_cost_revenue", "Выручка без с/с, ₽"),
              ("subst_cogs", "Подставлено упр. с/с, ₽")]
    a_cols = [("nm", "USK / артикул WB"), ("sa", "Артикул продавца"), ("brand", "Бренд"),
              ("category", "Категория"), ("title", "Наименование"), ("reason", "Причина"),
              ("action", "Что сделать"), ("unl_upd", "УПД с непривязанными строками"),
              ("unl_qty", "Не привязано, шт"), ("sold", "Продано, шт"), ("no_cost", "Без с/с, шт"),
              ("no_cost_pct", "Без с/с, %"), ("days", "Дней с продажами без с/с"),
              ("first_sale", "Первая продажа без с/с"), ("last_sale", "Последняя продажа без с/с"),
              ("upd_qty", "УПД «ВБ», шт"), ("upd_first", "Первый УПД «ВБ»"),
              ("upd_last", "Последний УПД «ВБ»"), ("retail_qty", "УПД «Розница», шт"),
              ("retail_last", "Последний УПД «Розница»"),
              ("no_cost_revenue", "Выручка без с/с, ₽"), ("subst_cogs", "Подставлено упр. с/с, ₽")]
    idx = lambda cols, key: [c for c, _ in cols].index(key)

    wb = Workbook()
    ws = wb.active
    ws.title = "По причинам"
    if not data["reasons"].empty:
        _write_table(ws, mp, "Контроль себестоимости", sub, extra,
                     [n for _, n in r_cols], _rows(data["reasons"], r_cols), totals=True,
                     freeze_cols=1, header_max=14,
                     col_formats={idx(r_cols, "no_cost_revenue"): money})
    else:
        _write_table(ws, mp, "Контроль себестоимости", sub, "Все продажи периода с себестоимостью",
                     ["Причина"], [], totals=False)

    ws = wb.create_sheet("По дням")
    if not data["days"].empty:
        _write_table(ws, mp, "По дням продаж", sub, extra,
                     [n for _, n in d_cols], _rows(data["days"], d_cols), totals=True,
                     freeze_cols=1, header_max=14,
                     col_formats={idx(d_cols, "no_cost_pct"): pctf,
                                  idx(d_cols, "no_cost_revenue"): money,
                                  idx(d_cols, "subst_cogs"): money})

    ws = wb.create_sheet("По артикулам")
    if not data["arts"].empty:
        _write_table(ws, mp, "По артикулам", sub, extra,
                     [n for _, n in a_cols], _rows(data["arts"], a_cols), totals=True,
                     freeze_cols=2, header_max=14,
                     col_formats={idx(a_cols, "nm"): "0", idx(a_cols, "no_cost_pct"): pctf,
                                  idx(a_cols, "upd_qty"): "#,##0", idx(a_cols, "retail_qty"): "#,##0",
                                  idx(a_cols, "unl_qty"): "#,##0",
                                  idx(a_cols, "no_cost_revenue"): money,
                                  idx(a_cols, "subst_cogs"): money})

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue(), f"Себестоимость {start:%d.%m.%Y}-{end:%d.%m.%Y}.xlsx"


def register_cogs_callbacks(app, date_picker_id, cat_multy_id, brand_multy_id, gender_multy_id):
    @app.callback(
        Output(COGS_EXPORT_DOWNLOAD_ID, "data"),
        Output(COGS_EXPORT_LOADING_ID, "children"),
        Input(COGS_EXPORT_BTN_ID, "n_clicks"),
        State(date_picker_id, "value"),
        State(cat_multy_id, "value"),
        State(brand_multy_id, "value"),
        State(gender_multy_id, "value"),
        prevent_initial_call=True,
    )
    def export_cogs(n, date_range, cats, brands, genders):
        if not n:
            return no_update, no_update
        content, name = build_cogs_excel(date_range, cats, brands, genders)
        return dcc.send_bytes(content, filename=name), ""
