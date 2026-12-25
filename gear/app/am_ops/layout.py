# gear/app/am_ops/layout.py
from __future__ import annotations

import dash_ag_grid as dag
import dash_mantine_components as dmc
from dash import dcc, html
from dash_iconify import DashIconify

from .config import APP_TITLE, COLORS, DIM_LABEL, DIMS, FONT, PLOTLY_CONFIG, PRESETS, SLICERS, STOCK_STATUS

PANEL = {"backgroundColor": COLORS["white"], "border": f"1px solid {COLORS['border']}", "padding": "16px"}
GRID2 = {"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(520px, 1fr))", "gap": "12px",
         "marginBottom": "12px"}
KGRID = {"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(190px, 1fr))", "gap": "12px",
         "margin": "14px 0 12px"}
DIM_DATA = [{"value": k, "label": v} for k, v in DIMS]


def caps(text: str, style: dict | None = None, **kw):
    return dmc.Text(text, size="xs", fw=600, c=COLORS["muted"], tt="uppercase",
                    style={"letterSpacing": ".05em", **(style or {})}, **kw)


def kpi(pid: str, title: str, icon: str, accent: str):
    return html.Div(style={**PANEL, "padding": "14px 16px", "borderTop": f"3px solid {accent}", "minWidth": 0},
                    children=[
        dmc.Group(justify="space-between", align="center", wrap="nowrap", children=[
            caps(title), DashIconify(icon=icon, width=18, color=accent)]),
        dmc.Group(gap=8, align="baseline", mt=6, wrap="nowrap", children=[
            dmc.Text(id=pid, children="—", fw=800, style={"fontSize": "24px", "lineHeight": 1.2}, c=COLORS["text"]),
            html.Span(id=f"{pid}-d", style={"fontSize": "12px", "fontWeight": 700}),
        ]),
        dmc.Text(id=f"{pid}-sub", children=" ", size="xs", c=COLORS["muted"], mt=2),
    ])


def panel(title: str, subtitle, graph_id: str, height: int = 340, right=None):
    head = dmc.Group(justify="space-between", align="flex-start", wrap="nowrap", children=[
        dmc.Stack(gap=0, children=[
            dmc.Text(title, fw=700, size="sm", c=COLORS["text"]),
            subtitle if not isinstance(subtitle, str) else dmc.Text(subtitle, size="xs", c=COLORS["muted"]),
        ]),
        right if right is not None else html.Span(),
    ])
    return html.Div(style={**PANEL, "minWidth": 0}, children=[
        head, html.Div(style={"height": "8px"}),
        dcc.Graph(id=graph_id, config=PLOTLY_CONFIG, responsive=True, style={"height": f"{height}px"}),
    ])


def field(label: str, component):
    return dmc.Stack(gap=4, children=[caps(label), component])


def header():
    slicers = [field(DIM_LABEL[c], dmc.MultiSelect(id=f"ao-f-{c}", data=[], placeholder="Все", searchable=True,
                                                   clearable=True, size="sm", maxDropdownHeight=320,
                                                   hidePickedOptions=True))
               for c in SLICERS]
    return html.Div(style={**PANEL, "borderTop": f"3px solid {COLORS['accent']}", "padding": "18px 20px"}, children=[
        dmc.Group(justify="space-between", align="flex-start", children=[
            dmc.Stack(gap=2, children=[
                caps("Дашборд · Армения · хранилище 1С", style={"letterSpacing": ".08em"}),
                dmc.Text(APP_TITLE, fw=800, style={"fontSize": "26px", "letterSpacing": "-.01em"}),
                dmc.Text(id="ao-subtitle", children=" ", size="sm", c=COLORS["muted"]),
            ]),
            dmc.Stack(gap=6, align="flex-end", children=[
                dmc.Group(gap=8, children=[
                    dmc.Badge(id="ao-status", children="—", variant="light", color="gray", radius=0, size="lg",
                              leftSection=DashIconify(icon="solar:database-linear", width=14)),
                    dmc.Button("Обновить", id="ao-refresh", variant="default", size="sm",
                               leftSection=DashIconify(icon="solar:refresh-linear", width=16)),
                ]),
                dmc.Text(id="ao-status-sub", children=" ", size="xs", c=COLORS["muted"]),
            ]),
        ]),
        dmc.Divider(my=14, color=COLORS["grid"]),
        html.Div(style={"display": "grid", "gridTemplateColumns": "minmax(200px,1fr) minmax(250px,1.2fr) auto auto auto",
                        "gap": "14px", "alignItems": "end"}, children=[
            field("Магазин", dmc.MultiSelect(id="ao-stores", data=[], placeholder="Все магазины", clearable=True,
                                             size="sm")),
            field("Период", dmc.DatePickerInput(id="ao-dates", type="range", valueFormat="DD.MM.YYYY",
                                                firstDayOfWeek=1, size="sm", allowSingleDateInRange=True,
                                                leftSection=DashIconify(icon="solar:calendar-linear", width=15))),
            field("Быстрый выбор", dmc.SegmentedControl(id="ao-preset", value="mtd", size="sm", data=PRESETS)),
            field("Валюта", dmc.SegmentedControl(id="ao-cur", value="AMD", size="sm",
                                                 data=[{"label": "AMD", "value": "AMD"},
                                                       {"label": "RUB", "value": "RUB"}])),
            field("Наименования", dmc.SegmentedControl(id="ao-lang", value="ru", size="sm", persistence="ru",
                                                       data=[{"label": "Арм", "value": "hy"},
                                                             {"label": "Рус", "value": "ru"}])),
        ]),
        html.Div(style={"display": "grid", "gridTemplateColumns": f"repeat({len(SLICERS)}, minmax(150px, 1fr))",
                        "gap": "14px", "marginTop": "12px"}, children=slicers),
    ])


MONEY = {"function": "params.value == null ? '' : d3.format(',.0f')(params.value).replace(/,/g, '\u00a0')"}
DEC1 = {"function": "params.value == null ? '' : params.value.toFixed(1).replace('.', ',')"}
DEC2 = {"function": "params.value == null ? '' : params.value.toFixed(2).replace('.', ',')"}
PCT = {"function": "params.value == null ? '' : params.value.toFixed(1).replace('.', ',') + '%'"}
DAYS = {"function": "params.value == null ? '' : Math.round(params.value) + ' дн'"}
NOSALE = {"function": "params.value == null ? (params.data && params.data.on_hand > 0 ? 'не продавался' : '') "
                      ": Math.round(params.value) + ' дн'"}
DATE = {"function": "params.value ? params.value.split('-').reverse().join('.') : ''"}
NUM = {"type": "rightAligned", "filter": "agNumberColumnFilter", "minWidth": 105}
MARGIN_STYLE = {"styleConditions": [
    {"condition": "params.value != null && params.value < 0", "style": {"color": COLORS["returns"], "fontWeight": 600}},
    {"condition": "params.value != null && params.value >= 50", "style": {"color": COLORS["accent"], "fontWeight": 600}},
]}
COVER_STYLE = {"styleConditions": [
    {"condition": "params.value != null && params.value < 14", "style": {"color": COLORS["amber"], "fontWeight": 700}},
    {"condition": "params.value != null && params.value > 180", "style": {"color": COLORS["muted"]}},
]}


def m(field: str, header: str, cur: str | None = None, **kw) -> dict:
    return {"field": field, "headerName": f"{header}, {cur}" if cur else header, "valueFormatter": MONEY, **NUM, **kw}


def sales_cols(keys: list[dict], cur: str, stock: bool = True) -> list[dict]:
    cols = keys + [
        m("rev", "Выручка без НДС", cur, sort="desc", minWidth=135, cellStyle={"fontWeight": 600}),
        {"field": "share", "headerName": "Доля, %", "valueFormatter": PCT, **NUM, "minWidth": 85},
        m("profit", "Валовая прибыль", cur, minWidth=135),
        {"field": "margin", "headerName": "Маржа, %", "valueFormatter": PCT, **NUM, "minWidth": 90,
         "cellStyle": MARGIN_STYLE},
        m("qty", "Продано, шт"),
        m("avg_price", "Ср. цена с НДС", cur),
        {"field": "disc_pct", "headerName": "Скидка, %", "valueFormatter": PCT, **NUM, "minWidth": 90},
        m("ret", "Возвраты", cur),
        {"field": "ret_pct", "headerName": "Возвраты, %", "valueFormatter": PCT, **NUM, "minWidth": 95},
        m("checks", "Чеков"),
    ]
    if stock:
        cols += [m("on_hand", "Остаток, шт"), m("stock_cost", "Остаток по себест.", cur, minWidth=130),
                 {"field": "cover", "headerName": "Хватит на", "valueFormatter": DAYS, **NUM, "minWidth": 95,
                  "cellStyle": COVER_STYLE}]
    return cols


def assort_cols(level: str, dim: str, cur: str) -> list[dict]:
    if level == "dim":
        keys = [{"field": dim, "headerName": DIM_LABEL.get(dim, dim), "pinned": "left", "minWidth": 180}]
    elif level == "article":
        keys = [{"field": "article", "headerName": "Артикул", "pinned": "left", "minWidth": 120},
                {"field": "name", "headerName": "Наименование", "pinned": "left", "width": 280, "tooltipField": "name"},
                {"field": "brand", "headerName": "Бренд", "minWidth": 110}]
    else:
        keys = [{"field": "article", "headerName": "Артикул", "pinned": "left", "minWidth": 120},
                {"field": "size", "headerName": "Размер", "pinned": "left", "width": 90},
                {"field": "name", "headerName": "Наименование", "width": 260, "tooltipField": "name"},
                {"field": "brand", "headerName": "Бренд", "minWidth": 110}]
    return sales_cols(keys, cur)


STATUS_CELL = {"styleConditions": [
    {"condition": "params.value == 'Заканчивается'", "style": {"color": COLORS["amber"], "fontWeight": 700}},
    {"condition": "params.value == 'Нет в наличии'", "style": {"color": COLORS["returns"], "fontWeight": 700}},
    {"condition": "params.value == 'Залежалось'", "style": {"color": COLORS["muted"], "fontWeight": 700}},
]}


def stock_cols(cur: str) -> list[dict]:
    return [
        {"field": "store", "headerName": "Магазин", "minWidth": 140},
        {"field": "article", "headerName": "Артикул", "pinned": "left", "minWidth": 120},
        {"field": "size", "headerName": "Размер", "pinned": "left", "width": 90},
        {"field": "name", "headerName": "Наименование", "width": 260, "tooltipField": "name"},
        {"field": "brand", "headerName": "Бренд", "minWidth": 110},
        {"field": "tg", "headerName": "TG", "minWidth": 110},
        {"field": "collection", "headerName": "Коллекция", "minWidth": 100},
        {"field": "status_label", "headerName": "Статус", "minWidth": 130, "cellStyle": STATUS_CELL},
        m("on_hand", "Остаток, шт", sort="desc"),
        m("sold_28", "Продано за 28 дн"),
        m("sold_90", "Продано за 90 дн"),
        {"field": "cover", "headerName": "Хватит на", "valueFormatter": DAYS, **NUM, "minWidth": 95,
         "cellStyle": COVER_STYLE},
        {"field": "last_sale", "headerName": "Последняя продажа", "valueFormatter": DATE, "minWidth": 120},
        {"field": "nosale_days", "headerName": "Без продаж", "valueFormatter": NOSALE, **NUM, "minWidth": 110},
        {"field": "quiet_days", "headerName": "Остаток не менялся", "valueFormatter": DAYS, **NUM, "minWidth": 110,
         "headerTooltip": "Дней с последнего изменения остатка (продажа, перемещение, приёмка). История остатков "
                          "в хранилище — с ноября 2026, поэтому больше этого срока не бывает"},
        m("cost_unit", "Себест. ед.", cur),
        m("retail_price", "Розн. цена", "AMD"),
        m("stock_cost", "Остаток по себест.", cur, minWidth=130),
        m("stock_retail", "Остаток в рознице", cur, minWidth=130),
    ]


def seller_cols(cur: str) -> list[dict]:
    return [
        {"field": "seller", "headerName": "Продавец", "pinned": "left", "minWidth": 180},
        m("rev", "Выручка без НДС", cur, sort="desc", minWidth=135, cellStyle={"fontWeight": 600}),
        {"field": "share", "headerName": "Доля, %", "valueFormatter": PCT, **NUM, "minWidth": 85},
        m("checks", "Чеков"),
        m("avg_check", "Средний чек с НДС", cur, minWidth=130),
        {"field": "upt", "headerName": "Шт в чеке", "valueFormatter": DEC2, **NUM, "minWidth": 90},
        m("per_day", "Выручка в день", cur),
        m("days", "Дней с продажами"),
        {"field": "margin", "headerName": "Маржа, %", "valueFormatter": PCT, **NUM, "minWidth": 90,
         "cellStyle": MARGIN_STYLE},
        m("disc_man", "Ручные скидки", cur),
        {"field": "disc_man_pct", "headerName": "Ручные скидки, %", "valueFormatter": PCT, **NUM, "minWidth": 110},
        m("ret", "Возвраты", cur),
        {"field": "ret_pct", "headerName": "Возвраты, %", "valueFormatter": PCT, **NUM, "minWidth": 95},
    ]


def grid(gid: str, cols: list[dict], height: int = 560, server: bool = False):
    paging = ({"rowModelType": "infinite", "cacheBlockSize": 100, "maxBlocksInCache": 50,
               "infiniteInitialRowCount": 0, "pagination": True, "paginationPageSize": 100}
              if server else {"pagination": True, "paginationPageSize": 100,
                              "paginationPageSizeSelector": [50, 100, 500, 1000]})
    return dag.AgGrid(
        id=gid, columnDefs=cols, **({"rowModelType": "infinite"} if server else {"rowData": []}),
        defaultColDef={"sortable": True, "resizable": True, "filter": True, "floatingFilter": True, "minWidth": 90,
                       "wrapHeaderText": True, "autoHeaderHeight": True},
        dashGridOptions={**{k: v for k, v in paging.items() if k != "rowModelType"}, "animateRows": False,
                         "enableCellTextSelection": True, "ensureDomOrder": True, "rowHeight": 34,
                         "headerHeight": 40, "floatingFiltersHeight": 34, "tooltipShowDelay": 300,
                         "pinnedBottomRowData": []},
        getRowStyle={"styleConditions": [{"condition": "params.node.rowPinned",
                                          "style": {"backgroundColor": COLORS["accent_soft"], "fontWeight": 700,
                                                    "borderTop": f"2px solid {COLORS['accent']}"}}]},
        className="ag-theme-quartz",
        style={"height": f"{height}px", "width": "100%", "--ag-font-family": FONT, "--ag-font-size": "13px",
               "--ag-header-background-color": COLORS["accent_bg"], "--ag-header-foreground-color": COLORS["dark"],
               "--ag-odd-row-background-color": "#F7F9F8", "--ag-row-hover-color": "#EAF3EF",
               "--ag-active-color": COLORS["accent"], "--ag-border-color": COLORS["border"],
               "--ag-row-border-color": COLORS["grid"], "--ag-wrapper-border-radius": "0px",
               "--ag-pinned-column-border": f"2px solid {COLORS['border']}"},
    )


def grid_panel(title: str, hint: str, gid: str, cols, controls=None, height: int = 560, server: bool = False):
    sid, xid = f"{gid}-search", f"{gid}-x"
    return html.Div(style=PANEL, children=[
        dmc.Group(justify="space-between", align="flex-end", mb=10, children=[
            dmc.Stack(gap=0, children=[dmc.Text(title, fw=700, size="sm"),
                                       dmc.Text(hint, size="xs", c=COLORS["muted"])]),
            dmc.Group(gap=10, children=[
                *(controls or []),
                dmc.TextInput(id=sid, placeholder="Поиск по всем колонкам…", size="xs", w=240, debounce=200,
                              leftSection=DashIconify(icon="solar:magnifer-linear", width=14)),
                dmc.Button("Excel", id=xid, size="xs", variant="light", color="teal",
                           leftSection=DashIconify(icon="solar:download-minimalistic-linear", width=14)),
            ]),
        ]),
        grid(gid, cols, height, server),
        dcc.Download(id=f"{gid}-dl"),
        dcc.Store(id=f"{gid}-sink"),
        dcc.Store(id=f"{gid}-params"),
    ])


def tab_summary():
    small = {"pagination": False, "animateRows": False, "rowHeight": 32, "headerHeight": 38,
             "enableCellTextSelection": True}
    style = {"width": "100%", "--ag-font-family": FONT, "--ag-font-size": "12.5px",
             "--ag-header-background-color": COLORS["accent_bg"], "--ag-header-foreground-color": COLORS["dark"],
             "--ag-odd-row-background-color": "#F7F9F8", "--ag-wrapper-border-radius": "0px",
             "--ag-border-color": COLORS["border"], "--ag-row-border-color": COLORS["grid"]}

    def table(gid, height):
        return dag.AgGrid(id=gid, rowData=[], columnDefs=period_cols("Месяц", "AMD"),
                          defaultColDef={"sortable": False, "resizable": True, "minWidth": 90,
                                         "wrapHeaderText": True, "autoHeaderHeight": True},
                          dashGridOptions=small, className="ag-theme-quartz", style={**style, "height": f"{height}px"})
    return html.Div(style={"marginTop": "14px"}, children=[
        dmc.Text(id="ao-sum-head", children=" ", size="xs", c=COLORS["muted"], mb=8),
        html.Div(id="ao-sum-cards", style={"display": "grid", "gap": "12px", "marginBottom": "12px",
                                           "gridTemplateColumns": "repeat(auto-fit, minmax(340px, 1fr))"}),
        html.Div(style=GRID2, children=[
            panel("По месяцам", "Последние 12 месяцев; над столбцом — выручка; светлый — текущий месяц (неполный)",
                  "ao-sum-months", 340),
            panel("По неделям", "Последние 12 недель (пн–вс); светлая — текущая неполная", "ao-sum-weeks", 340),
        ]),
        html.Div(style={**PANEL, "marginBottom": "12px"}, children=[
            dmc.Text("Сравнение месяцев", fw=700, size="sm"),
            dmc.Text("Последние 6 месяцев; текущий — с 1-го числа по последний день с продажами", size="xs",
                     c=COLORS["muted"], mb=8),
            table("ao-sum-mtab", 260),
        ]),
        html.Div(style=PANEL, children=[
            dmc.Text("Сравнение недель", fw=700, size="sm"),
            dmc.Text("Последние 8 недель (пн–вс)", size="xs", c=COLORS["muted"], mb=8),
            table("ao-sum-wtab", 330),
        ]),
    ])


def period_cols(first: str, cur: str) -> list[dict]:
    return [
        {"field": "label", "headerName": first, "pinned": "left", "minWidth": 150, "cellStyle": {"fontWeight": 600}},
        m("rev", "Выручка без НДС", cur, minWidth=130, cellStyle={"fontWeight": 600}),
        {"field": "mom", "headerName": "К пред. периоду", "valueFormatter": PCT, **NUM, "minWidth": 100,
         "cellStyle": {"styleConditions": [
             {"condition": "params.value != null && params.value < 0", "style": {"color": COLORS["returns"]}},
             {"condition": "params.value != null && params.value > 0", "style": {"color": COLORS["accent"]}}]}},
        m("per_day", "В день", cur),
        m("checks", "Чеков"),
        m("avg_check", "Средний чек с НДС", cur, minWidth=120),
        {"field": "upt", "headerName": "Шт в чеке", "valueFormatter": DEC2, **NUM, "minWidth": 85},
        {"field": "margin", "headerName": "Маржа, %", "valueFormatter": PCT, **NUM, "minWidth": 85,
         "cellStyle": MARGIN_STYLE},
        {"field": "disc_pct", "headerName": "Скидка, %", "valueFormatter": PCT, **NUM, "minWidth": 85},
        {"field": "ret_pct", "headerName": "Возвраты, %", "valueFormatter": PCT, **NUM, "minWidth": 90},
        m("qty", "Продано, шт"),
    ]


def tab_overview():
    kpis = [("ao-k-rev", "Выручка без НДС", "solar:wallet-money-linear", COLORS["accent"]),
            ("ao-k-profit", "Валовая прибыль", "solar:graph-up-linear", COLORS["amber"]),
            ("ao-k-checks", "Чеков", "solar:bill-list-linear", COLORS["blue"]),
            ("ao-k-qty", "Продано, шт", "solar:t-shirt-linear", COLORS["accent_2"]),
            ("ao-k-disc", "Скидки", "solar:tag-linear", "#7C5CA8"),
            ("ao-k-ret", "Возвраты", "solar:undo-left-round-linear", COLORS["returns"])]
    gran = dmc.SegmentedControl(id="ao-gran", value="day", size="xs",
                                data=[{"label": "Дни", "value": "day"}, {"label": "Недели", "value": "week"},
                                      {"label": "Месяцы", "value": "month"}])
    ov_dim = dmc.Select(id="ao-ov-dim", data=DIM_DATA, value="tg", size="xs", w=170, allowDeselect=False)
    return html.Div(children=[
        html.Div(style=KGRID, children=[kpi(*k) for k in kpis]),
        html.Div(style=GRID2, children=[
            panel("Динамика", dmc.Text(id="ao-dyn-sub", children=" ", size="xs", c=COLORS["muted"]), "ao-dyn",
                  right=gran),
            panel("Когда покупают", "Средняя выручка по дню недели и часу", "ao-heat"),
            panel("Топ-15 артикулов", "По выручке без НДС; подпись — валовая маржа", "ao-top", 460),
            panel("Структура выручки", "Размер — выручка, цвет — маржа", "ao-ov-tree", 460, right=ov_dim),
        ]),
    ])


def tab_assort():
    dim = dmc.Select(id="ao-dim", data=DIM_DATA, value="brand", size="xs", w=180, allowDeselect=False)
    lvl = dmc.SegmentedControl(id="ao-lvl", value="dim", size="xs", data=[
        {"label": "Разрез", "value": "dim"}, {"label": "Артикул", "value": "article"},
        {"label": "Артикул + размер", "value": "sku"}])
    return html.Div(style={"marginTop": "14px"}, children=[
        html.Div(style=GRID2, children=[
            panel("Структура", "Размер — выручка без НДС, цвет — валовая маржа", "ao-tree", 420, right=dim),
            panel("Продажи против остатка", "Доля в выручке периода и доля в текущем остатке по себестоимости: "
                  "серый длиннее зелёного — товара больше, чем он продаётся", "ao-svs", 420),
        ]),
        grid_panel("Ассортимент", "Продажи за период, текущий остаток и на сколько дней его хватит при продажах "
                   "последних 28 дней", "ao-grid-as", assort_cols("dim", "brand", "AMD"), controls=[lvl],
                   server=True),
    ])


def tab_stock():
    kpis = [("ao-s-cost", "Остаток по себестоимости", "solar:box-linear", COLORS["blue"]),
            ("ao-s-retail", "Остаток в розничных ценах", "solar:tag-price-linear", COLORS["accent"]),
            ("ao-s-qty", "Остаток, шт", "solar:t-shirt-linear", COLORS["accent_2"]),
            ("ao-s-cover", "Хватит на", "solar:hourglass-linear", COLORS["amber"]),
            ("ao-s-low", "Заканчивается", "solar:danger-triangle-linear", COLORS["returns"]),
            ("ao-s-dead", "Залежалось", "solar:moon-sleep-linear", COLORS["cost"])]
    sdim = dmc.Select(id="ao-st-dim", data=DIM_DATA, value="tg", size="xs", w=170, allowDeselect=False)
    status = dmc.SegmentedControl(id="ao-st-filter", value="all", size="xs", data=STOCK_STATUS)
    slvl = dmc.SegmentedControl(id="ao-st-lvl", value="article", size="xs", data=[
        {"label": "Артикул", "value": "article"}, {"label": "Артикул + размер", "value": "sku"}])
    return html.Div(children=[
        html.Div(style=KGRID, children=[kpi(*k) for k in kpis]),
        html.Div(style={**GRID2, "gridTemplateColumns": "minmax(520px, 2fr) minmax(320px, 1fr)"}, children=[
            panel("Остаток по разрезу", "По себестоимости; подпись — на сколько дней хватит", "ao-st-bar", 380,
                  right=sdim),
            panel("Состояние ассортимента", "Позиции «артикул + размер + магазин»", "ao-st-status", 380),
        ]),
        grid_panel("Остатки", "Ночной срез 1С; период на остатки не влияет, магазин и фильтры шапки — влияют. "
                   "«Заканчивается» — меньше чем на 14 дней продаж, «Залежалось» — нет продаж 90 дней",
                   "ao-grid-st", stock_cols("AMD"), controls=[slvl, status], server=True),
    ])


def tab_sellers():
    return html.Div(style={"marginTop": "14px"}, children=[
        html.Div(style=GRID2, children=[
            panel("Выручка по продавцам", "Возвраты — на продавца исходного чека", "ao-sel-chart", 380),
        ]),
        grid_panel("Продавцы", "Средний чек и шт в чеке — по чекам, где продавец пробил хотя бы одну позицию",
                   "ao-grid-sel", seller_cols("AMD"), height=460),
    ])


def tab_customers():
    kpis = [("ao-c-share", "Чеки с картой", "solar:card-linear", COLORS["accent"]),
            ("ao-c-cust", "Покупателей с картой", "solar:users-group-rounded-linear", COLORS["blue"]),
            ("ao-c-repeat", "Купили повторно", "solar:repeat-linear", COLORS["amber"]),
            ("ao-c-avg", "Средний чек с картой", "solar:bill-check-linear", COLORS["accent_2"]),
            ("ao-c-bonus", "Оплачено бонусами", "solar:gift-linear", "#7C5CA8")]
    pg = dmc.SegmentedControl(id="ao-pay-gran", value="week", size="xs", data=[
        {"label": "Дни", "value": "day"}, {"label": "Недели", "value": "week"}, {"label": "Месяцы", "value": "month"}])
    return html.Div(children=[
        html.Div(style=KGRID, children=[kpi(*k) for k in kpis]),
        html.Div(style={**GRID2, "gridTemplateColumns": "minmax(520px, 2fr) minmax(320px, 1fr)"}, children=[
            panel("Оплаты по способам", "Сумма чеков по способу оплаты", "ao-pay", 360, right=pg),
            panel("Структура оплат", "За выбранный период", "ao-pay-share", 360),
        ]),
        html.Div(style=GRID2, children=[
            panel("Покупатели с картой по месяцам", "Новые — первая покупка по карте в этом месяце", "ao-cust-m", 360),
        ]),
    ])


def build():
    tabs = dmc.Tabs(id="ao-tabs", value="summary", color="teal", variant="outline", radius=0, mt=14, children=[
        dmc.TabsList(children=[
            dmc.TabsTab("Сводка", value="summary", leftSection=DashIconify(icon="solar:clipboard-list-linear", width=16)),
            dmc.TabsTab("Обзор", value="overview", leftSection=DashIconify(icon="solar:chart-2-linear", width=16)),
            dmc.TabsTab("Ассортимент", value="assort", leftSection=DashIconify(icon="solar:hanger-linear", width=16)),
            dmc.TabsTab("Остатки", value="stock", leftSection=DashIconify(icon="solar:box-linear", width=16)),
            dmc.TabsTab("Продавцы", value="sellers",
                        leftSection=DashIconify(icon="solar:user-id-linear", width=16)),
            dmc.TabsTab("Покупатели и оплаты", value="cust",
                        leftSection=DashIconify(icon="solar:card-linear", width=16)),
        ]),
        dmc.TabsPanel(tab_summary(), value="summary"),
        dmc.TabsPanel(tab_overview(), value="overview"),
        dmc.TabsPanel(tab_assort(), value="assort"),
        dmc.TabsPanel(tab_stock(), value="stock"),
        dmc.TabsPanel(tab_sellers(), value="sellers"),
        dmc.TabsPanel(tab_customers(), value="cust"),
    ])
    return dmc.MantineProvider(
        theme={"primaryColor": "teal", "fontFamily": FONT, "headings": {"fontFamily": FONT}, "defaultRadius": 0},
        children=html.Div(style={"minHeight": "100vh", "backgroundColor": COLORS["page"], "padding": "18px 22px 40px",
                                 "fontFamily": FONT}, children=[
            dcc.Store(id="ao-version", data=0),
            header(),
            dcc.Loading(type="dot", color=COLORS["accent"], delay_show=400, children=tabs),
        ]),
    )


layout = build()
