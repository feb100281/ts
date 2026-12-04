# gear/app/daily_sales/cogs_control/layout.py
"""Вкладка «Себестоимость»: контроль продаж без себестоимости."""
from __future__ import annotations

from datetime import date, timedelta

import dash_mantine_components as dmc
from dash import html

from ..fbs_orders.charts import INK_MUTED, INK_SECONDARY, STATUS_CRITICAL, STATUS_GOOD, STATUS_SERIOUS
from ..fbs_orders.layout import HAIRLINE, SURFACE, _INT_FMT, _MONEY_FMT, _card, _section
from ..supplies_cost.layout import _DATE_FMT, _PCT1_FMT, _PCT_STYLE, _col, _grid, _num, _stat
from ..ui import excel_action_icon, loading_placeholder
from .data import collect
from .export import COGS_EXPORT_BTN_ID, COGS_EXPORT_LOADING_ID

COGS_TAB_VALUE = "7"
DEFAULT_DAYS = 30

_REASON_STYLE = {"styleConditions": [
    {"condition": "params.value && params.value.startsWith('🔴')",
     "style": {"color": "#A33A3A", "fontWeight": "600"}},
    {"condition": "params.value && params.value.startsWith('🟠')",
     "style": {"color": "#B35309", "fontWeight": "600"}},
    {"condition": "params.value && params.value.startsWith('🟣')",
     "style": {"color": "#6B3FA0", "fontWeight": "600"}},
    {"condition": "params.value && params.value.startsWith('🟡')",
     "style": {"color": "#8A6D00", "fontWeight": "600"}},
]}

DAY_COLUMNS = [
    _col("d", "Дата продажи", 130, _DATE_FMT, pinned="left"),
    _col("sold", "Продано, шт", 120, _INT_FMT, aggregate="sum"),
    _col("no_cost", "Без с/с, шт", 120, _INT_FMT, aggregate="sum"),
    _col("no_cost_pct", "Без с/с, %", 115, _PCT1_FMT, style=_PCT_STYLE),
    _col("no_stock", "Не хватило приходов (есть прошлая с/с), шт", 210, _INT_FMT, aggregate="sum"),
    _col("no_income", "Нет с/с вообще, шт", 160, _INT_FMT, aggregate="sum"),
    _col("no_cost_revenue", "Выручка без с/с, ₽", 160, _MONEY_FMT, aggregate="sum"),
    _col("subst_cogs", "Подставлено упр. с/с, ₽", 160, _MONEY_FMT, aggregate="sum"),
]

ART_COLUMNS = [
    _col("nm", "USK / артикул WB", 140, pinned="left"),
    _col("sa", "Артикул продавца", 170),
    _col("brand", "Бренд", 130),
    _col("category", "Категория", 150),
    _col("title", "Наименование", 220),
    _col("reason", "Причина", 300, style=_REASON_STYLE),
    _col("action", "Что сделать", 360),
    _col("unl_upd", "УПД с непривязанными строками", 200),
    _col("unl_qty", "Не привязано, шт", 130, _INT_FMT),
    _col("sold", "Продано, шт", 115, _INT_FMT, aggregate="sum"),
    _col("no_cost", "Без с/с, шт", 115, _INT_FMT, aggregate="sum"),
    _col("no_cost_pct", "Без с/с, %", 110, _PCT1_FMT, style=_PCT_STYLE),
    _col("days", "Дней с продажами без с/с", 140, _INT_FMT),
    _col("first_sale", "Первая продажа без с/с", 150, _DATE_FMT),
    _col("last_sale", "Последняя продажа без с/с", 160, _DATE_FMT),
    _col("upd_qty", "УПД «ВБ», шт", 120, _INT_FMT),
    _col("upd_first", "Первый УПД «ВБ»", 140, _DATE_FMT),
    _col("upd_last", "Последний УПД «ВБ»", 150, _DATE_FMT),
    _col("retail_qty", "УПД «Розница», шт", 140, _INT_FMT),
    _col("retail_last", "Последний УПД «Розница»", 170, _DATE_FMT),
    _col("no_cost_revenue", "Выручка без с/с, ₽", 150, _MONEY_FMT, aggregate="sum"),
    _col("subst_cogs", "Подставлено упр. с/с, ₽", 150, _MONEY_FMT, aggregate="sum"),
]

REASON_COLUMNS = [
    _col("reason", "Причина", 340, pinned="left", style=_REASON_STYLE),
    _col("action", "Что сделать", 480),
    _col("arts", "Артикулов", 110, _INT_FMT, aggregate="sum"),
    _col("units", "Без с/с, шт", 110, _INT_FMT, aggregate="sum"),
    _col("no_cost_revenue", "Выручка без с/с, ₽", 150, _MONEY_FMT, aggregate="sum"),
]


def _money(v):
    return f"{v / 1_000_000:,.1f} млн ₽".replace(",", " ") if abs(v) >= 1_000_000 \
        else f"{v:,.0f} ₽".replace(",", " ")


def cogs_layout(start=None, end=None, cat_list=None, brand_list=None, gender_list=None,
                period_selected=True):
    if not period_selected or not (start and end):
        end = date.today() - timedelta(days=1)
        start = end - timedelta(days=DEFAULT_DAYS - 1)
    data = collect(start, end, cat_list, brand_list, gender_list)
    k = data["kpi"]
    pct = f"{100.0 * k['no_cost'] / k['sold']:.1f} %" if k["sold"] else "—"
    s, e = pd_date(start), pd_date(end)

    head = html.Div(
        style={"padding": "12px 16px", "marginBottom": "16px", "backgroundColor": SURFACE,
               "border": f"1px solid {HAIRLINE}", "borderRadius": "8px",
               "display": "flex", "justifyContent": "space-between", "alignItems": "center",
               "gap": "16px", "flexWrap": "wrap"},
        children=[html.Div([
            dmc.Text(f"Продажи без себестоимости · {s:%d.%m.%Y} – {e:%d.%m.%Y}"
                     + ("" if period_selected else f" (последние {DEFAULT_DAYS} дней)"),
                     size="13px", fw=600),
            dmc.Text("«Без с/с» — при списании по FIFO на дату продажи себестоимость не нашлась. "
                     "В управленческом финрезе такие продажи считаются по последней известной "
                     "управленческой себестоимости или по условной 620 ₽ за шт, если её нет",
                     size="12px", c=INK_MUTED, mt=2),
        ]),
            dmc.Group(gap=8, children=[
                excel_action_icon(button_id=COGS_EXPORT_BTN_ID,
                                  tooltip="Скачать контроль себестоимости в Excel"),
                loading_placeholder(component_id=COGS_EXPORT_LOADING_ID, color=STATUS_GOOD),
            ]),
        ],
    )
    tiles = html.Div(
        style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(215px, 1fr))",
               "gap": "10px", "marginBottom": "16px"},
        children=[
            _stat("Продано без с/с", _num(k["no_cost"]), f"{pct} от {_num(k['sold'])} продаж",
                  accent=STATUS_CRITICAL if k["no_cost"] else STATUS_GOOD),
            _stat("Артикулов без с/с", _num(k["arts"]), "хотя бы одна продажа без с/с"),
            _stat("Не хватило приходов", _num(k["no_stock"]),
                  "есть прошлая с/с — подставлена она", accent=STATUS_SERIOUS),
            _stat("Нет с/с вообще", _num(k["no_income"]), "подставлена условная 620 ₽/шт",
                  accent=STATUS_CRITICAL if k["no_income"] else STATUS_GOOD),
            _stat("Выручка без с/с", _money(k["no_cost_revenue"]),
                  f"подставлено упр. с/с: {_money(k['subst_cogs'])}"),
        ],
    )
    if not k["no_cost"]:
        return html.Div([head, tiles, _card(dmc.Text("Все продажи периода с себестоимостью",
                                                     size="13px", c=INK_SECONDARY), "20px")])
    return html.Div([
        head, tiles,
        _section("По причинам", "Почему не нашлась себестоимость и что с этим делать. "
                                "Причина определяется по артикулу целиком",
                 _grid(data["reasons"], REASON_COLUMNS, "cogs-reasons", height="240px",
                       totals_field="reason")),
        _section("По дням продаж", "Сколько продаж каждого дня ушло без себестоимости",
                 _grid(data["days"], DAY_COLUMNS, "cogs-days", height="380px", totals_field="d")),
        _section("По артикулам", "Артикулы с продажами без себестоимости за период; "
                                 "УПД — приходные с ценой по USK за всё время",
                 _grid(data["arts"], ART_COLUMNS, "cogs-arts", height="560px", totals_field="nm",
                       search_placeholder="Артикул, бренд, наименование")),
    ])


def pd_date(v):
    import pandas as pd
    return pd.Timestamp(v)
