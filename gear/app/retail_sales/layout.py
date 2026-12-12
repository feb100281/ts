# gear/app/retail_sales/layout.py
from __future__ import annotations

import dash_ag_grid as dag
import dash_mantine_components as dmc
from dash import dcc, html
from dash_iconify import DashIconify

from .config import APP_TITLE, COLORS, CURRENCIES, FONT, GROUPINGS, PLOTLY_CONFIG

PANEL = {"backgroundColor": COLORS["white"], "border": f"1px solid {COLORS['border']}", "padding": "16px"}

KPIS = [
    ("rev", "Выручка нетто", "solar:wallet-money-linear", COLORS["accent"]),
    ("profit", "Валовая прибыль", "solar:graph-up-linear", COLORS["amber"]),
    ("cogs", "Себестоимость", "solar:box-linear", COLORS["cost"]),
    ("checks", "Чеков", "solar:bill-list-linear", COLORS["blue"]),
    ("qty", "Продано, шт", "solar:t-shirt-linear", COLORS["accent_2"]),
    ("ret", "Возвраты", "solar:undo-left-round-linear", COLORS["returns"]),
]


def kpi(key: str, title: str, icon: str, accent: str):
    return html.Div(
        style={**PANEL, "padding": "14px 16px", "borderTop": f"3px solid {accent}", "minWidth": 0},
        children=[
            dmc.Group(justify="space-between", align="center", wrap="nowrap", children=[
                dmc.Text(title, size="xs", fw=600, c=COLORS["muted"], tt="uppercase", style={"letterSpacing": ".05em"}),
                DashIconify(icon=icon, width=18, color=accent),
            ]),
            dmc.Text(id=f"rs-kpi-{key}", children="—", fw=800, style={"fontSize": "24px", "lineHeight": 1.2},
                     c=COLORS["text"], mt=6),
            dmc.Text(id=f"rs-kpi-{key}-sub", children=" ", size="xs", c=COLORS["muted"], mt=2),
        ],
    )


def panel(title: str, subtitle: str, graph_id: str, height: int = 340):
    return html.Div(style={**PANEL, "minWidth": 0}, children=[
        dmc.Text(title, fw=700, size="sm", c=COLORS["text"]),
        dmc.Text(subtitle, size="xs", c=COLORS["muted"], mb=8),
        dcc.Graph(id=graph_id, config=PLOTLY_CONFIG, style={"height": f"{height}px"}),
    ])


def field(label: str, component):
    return dmc.Stack(gap=4, children=[
        dmc.Text(label, size="xs", fw=600, c=COLORS["muted"], tt="uppercase", style={"letterSpacing": ".05em"}),
        component,
    ])


def header():
    return html.Div(style={**PANEL, "borderTop": f"3px solid {COLORS['accent']}", "padding": "18px 20px"}, children=[
        dmc.Group(justify="space-between", align="flex-start", children=[
            dmc.Stack(gap=2, children=[
                dmc.Text("Дашборд · Армения · 1С", size="xs", fw=600, c=COLORS["muted"], tt="uppercase",
                         style={"letterSpacing": ".08em"}),
                dmc.Text(APP_TITLE, fw=800, style={"fontSize": "26px", "letterSpacing": "-.01em"}),
                dmc.Text(id="rs-subtitle", children=" ", size="sm", c=COLORS["muted"]),
            ]),
            dmc.Group(gap=8, children=[
                dmc.Button("Загрузить продажи", id="rs-up-open", variant="light", color="teal", size="sm",
                           style={"display": "none"},
                           leftSection=DashIconify(icon="solar:upload-minimalistic-linear", width=16)),
                dmc.Button("Обновить данные", id="rs-refresh", variant="default", size="sm",
                           leftSection=DashIconify(icon="solar:refresh-linear", width=16)),
                dmc.Button("Скачать отчёт Excel", id="rs-export", color="teal", size="sm",
                           leftSection=DashIconify(icon="solar:download-minimalistic-linear", width=16)),
            ]),
        ]),
        dmc.Divider(my=14, color=COLORS["grid"]),
        html.Div(style={"display": "grid", "gridTemplateColumns": "minmax(200px,1fr) minmax(260px,1.3fr) auto auto auto",
                        "gap": "14px", "alignItems": "end"}, children=[
            field("Компания", dmc.Select(id="rs-company", data=[], placeholder="Все компании", clearable=True,
                                         size="sm")),
            field("Период", dmc.DatePickerInput(id="rs-dates", type="range", valueFormat="DD.MM.YYYY",
                                                firstDayOfWeek=1, size="sm", allowSingleDateInRange=True,
                                                leftSection=DashIconify(icon="solar:calendar-linear", width=15))),
            field("Быстрый выбор", dmc.SegmentedControl(id="rs-preset", value="month", size="sm", data=[
                {"label": "Посл. месяц", "value": "month"}, {"label": "3 мес.", "value": "q"},
                {"label": "12 мес.", "value": "year"}, {"label": "Всё", "value": "all"}])),
            field("Валюта", dmc.SegmentedControl(id="rs-currency", value="AMD", data=CURRENCIES, size="sm")),
            field("Наименования", dmc.SegmentedControl(id="rs-lang", value="hy", size="sm", persistence=True,
                                                       data=[{"label": "Арм", "value": "hy"},
                                                             {"label": "Рус", "value": "ru"}])),
        ]),
    ])


MONEY = {"function": "params.value == null ? '' : d3.format(',.0f')(params.value).replace(/,/g, '\u00a0')"}
INT = MONEY
PCT = {"function": "params.value == null ? '' : params.value.toFixed(1).replace('.', ',') + '%'"}
def LABEL(field: str) -> dict:
    """Готовая подпись с сервера (поле <field>_label); значение и сортировка — по дате."""
    return {"function": f"params.data && params.data.{field}_label ? params.data.{field}_label : (params.value || '')"}


def DATECOL(field: str, header: str, **kw) -> dict:
    return {"field": field, "headerName": header, "valueFormatter": LABEL(field),
            "filter": "agTextColumnFilter",
            "filterValueGetter": {"function": f"params.data ? params.data.{field}_label : ''"}, **kw}

NUM_COL = {"type": "rightAligned", "filter": "agNumberColumnFilter", "minWidth": 110}


def column_defs(level: str, cur: str) -> list[dict]:
    head = {
        "model": [{"field": "article_invoice", "headerName": "Модель", "pinned": "left", "minWidth": 110},
                  {"field": "name", "headerName": "Наименование", "pinned": "left", "width": 300,
                   "tooltipField": "name"}],
        "sku": [{"field": "article", "headerName": "Артикул", "pinned": "left", "minWidth": 120},
                {"field": "size", "headerName": "Размер", "pinned": "left", "width": 90},
                {"field": "name", "headerName": "Наименование", "minWidth": 260, "flex": 2, "tooltipField": "name"}],
        "check": [{"field": "doc_number", "headerName": "Чек", "pinned": "left", "minWidth": 140},
                  DATECOL("d", "Дата", pinned="left", minWidth=110)],
        "day": [DATECOL("d", "Дата", pinned="left", minWidth=120)],
        "week": [DATECOL("week", "Неделя (пн–вс)", pinned="left", minWidth=190),
                 {"field": "week_no", "headerName": "№ недели", "pinned": "left", "minWidth": 110}],
        "month": [DATECOL("month", "Месяц", pinned="left", minWidth=130)],
    }[level]
    margin_style = {"styleConditions": [
        {"condition": "params.value != null && params.value < 0",
         "style": {"color": COLORS["returns"], "fontWeight": 600}},
        {"condition": "params.value != null && params.value >= 50",
         "style": {"color": COLORS["accent"], "fontWeight": 600}},
    ]}
    body = [
        {"field": "qty", "headerName": "Продано, шт", "valueFormatter": INT, **NUM_COL},
        {"field": "qty_ret", "headerName": "Возврат, шт", "valueFormatter": INT, **NUM_COL},
        {"field": "rev", "headerName": f"Выручка нетто, {cur}", "valueFormatter": MONEY, **NUM_COL,
         "sort": "desc", "minWidth": 140, "cellStyle": {"fontWeight": 600}},
        {"field": "rev_vat", "headerName": f"Выручка с НДС, {cur}", "valueFormatter": MONEY, **NUM_COL,
         "minWidth": 140},
        {"field": "vat", "headerName": f"НДС, {cur}", "valueFormatter": MONEY, **NUM_COL},
        {"field": "share", "headerName": "Доля, %", "valueFormatter": PCT, **NUM_COL, "minWidth": 90},
        {"field": "ret", "headerName": f"Возвраты, {cur}", "valueFormatter": MONEY, **NUM_COL},
        {"field": "cogs", "headerName": f"Себестоимость, {cur}", "valueFormatter": MONEY, **NUM_COL,
         "minWidth": 140},
        {"field": "profit", "headerName": f"Валовая прибыль, {cur}", "valueFormatter": MONEY, **NUM_COL,
         "minWidth": 150},
        {"field": "margin", "headerName": "Маржа, %", "valueFormatter": PCT, **NUM_COL, "minWidth": 95,
         "cellStyle": margin_style},
        {"field": "disc", "headerName": f"Скидки, {cur}", "valueFormatter": MONEY, **NUM_COL},
        {"field": "checks", "headerName": "Чеков", "valueFormatter": INT, **NUM_COL, "minWidth": 90},
    ]
    if level in ("day", "week", "month"):              # время — по порядку, остальное — по выручке
        head[0]["sort"] = "asc"
        for c in body:
            c.pop("sort", None)
    if level in ("model", "sku"):
        body.append(DATECOL("last", "Последняя продажа", minWidth=130))
    return head + body


def grid_section():
    return html.Div(style=PANEL, children=[
        dmc.Group(justify="space-between", align="flex-end", mb=10, children=[
            dmc.Stack(gap=0, children=[
                dmc.Text("Детализация", fw=700, size="sm"),
                dmc.Text("Клик по заголовку — сортировка (Shift — по нескольким); строка под заголовком — фильтр "
                         "по колонке; поиск справа — по всем колонкам. Ключевые колонки закреплены слева.",
                         size="xs", c=COLORS["muted"]),
            ]),
            dmc.Group(gap=10, children=[
                dmc.SegmentedControl(id="rs-group", value="model", data=GROUPINGS, size="xs"),
                dmc.TextInput(id="rs-search", placeholder="Поиск: модель, артикул, название, чек…", size="xs",
                              w=300, leftSection=DashIconify(icon="solar:magnifer-linear", width=14),
                              debounce=150),
            ]),
        ]),
        dag.AgGrid(
            id="rs-grid", rowData=[], columnDefs=column_defs("model", "AMD"),
            defaultColDef={"sortable": True, "resizable": True, "filter": True, "floatingFilter": True,
                           "minWidth": 90, "wrapHeaderText": True, "autoHeaderHeight": True,
                           "suppressHeaderMenuButton": False},
            getRowStyle={"styleConditions": [
                {"condition": "params.node.rowPinned",
                 "style": {"backgroundColor": COLORS["accent_soft"], "fontWeight": 700,
                           "borderTop": f"2px solid {COLORS['accent']}"}},
            ]},
            dashGridOptions={"pagination": True, "paginationPageSize": 100,
                             "paginationPageSizeSelector": [50, 100, 500, 1000], "animateRows": False,
                             "enableCellTextSelection": True, "ensureDomOrder": True, "rowHeight": 34,
                             "headerHeight": 40, "floatingFiltersHeight": 34, "tooltipShowDelay": 300,
                             "suppressDragLeaveHidesColumns": True, "pinnedBottomRowData": []},
            className="ag-theme-quartz",
            style={"height": "640px", "width": "100%",
                   "--ag-font-family": FONT, "--ag-font-size": "13px",
                   "--ag-header-background-color": COLORS["accent_bg"],
                   "--ag-header-foreground-color": COLORS["dark"],
                   "--ag-odd-row-background-color": "#F7F9F8",
                   "--ag-row-hover-color": "#EAF3EF",
                   "--ag-range-selection-border-color": COLORS["accent"],
                   "--ag-active-color": COLORS["accent"],
                   "--ag-border-color": COLORS["border"],
                   "--ag-row-border-color": COLORS["grid"],
                   "--ag-wrapper-border-radius": "0px",
                   "--ag-pinned-column-border": f"2px solid {COLORS['border']}"},
        ),
    ])


def upload_modal():
    return dmc.Modal(id="rs-up-modal", title=dmc.Text("Загрузка продаж из 1С", fw=800, size="lg"), size="xl",
                     radius=0, children=[
        dmc.Text("Файл «Продажи и возвраты» из 1С (.xlsx). Заменяются только дни, которые есть в файле — можно грузить "
                 "месяц, неделю или один закрытый день. Тот же файл повторно пропускается. Новые наименования "
                 "переводятся на русский сами. После загрузки — шестерёнка мэн пака.", size="sm", c=COLORS["muted"]),
        dcc.Upload(id="rs-upload", accept=".xlsx", children=html.Div([
            DashIconify(icon="solar:upload-minimalistic-linear", width=28, color=COLORS["accent"]),
            dmc.Text("Перетащите файл сюда или нажмите, чтобы выбрать", size="sm", fw=600, mt=6),
        ], style={"textAlign": "center"}), style={
            "marginTop": "14px", "padding": "24px 12px", "border": f"1.5px dashed {COLORS['accent']}",
            "backgroundColor": COLORS["accent_bg"], "cursor": "pointer"}),
        dmc.Checkbox(id="rs-up-force", label="Перечитать, даже если этот файл уже загружали", size="xs", mt=10),
        html.Div(id="rs-up-msg", style={"marginTop": "10px"}),
        dmc.Group(justify="space-between", mt=14, mb=6, children=[
            dmc.Text("Журнал загрузки", fw=700, size="sm"),
            dmc.Badge(id="rs-up-status", children="—", color="gray", variant="light", radius=0),
        ]),
        html.Pre(id="rs-up-log", style={"height": "220px", "overflow": "auto", "margin": 0, "padding": "10px 12px",
                                       "backgroundColor": "#0F1A17", "color": "#D7E5DF", "fontSize": "12px",
                                       "fontFamily": "ui-monospace, SFMono-Regular, Menlo, monospace",
                                       "whiteSpace": "pre-wrap"}),
        dmc.Text("Загруженные месяцы", fw=700, size="sm", mt=14, mb=6),
        dag.AgGrid(id="rs-up-months", rowData=[], columnDefs=[
            {"field": "owner__name", "headerName": "Компания", "minWidth": 200},
            {"field": "period_label", "headerName": "Месяц", "minWidth": 90},
            {"field": "net", "headerName": "Продажи нетто без НДС", "valueFormatter": MONEY, **NUM_COL},
            {"field": "cost_net", "headerName": "Себестоимость", "valueFormatter": MONEY, **NUM_COL},
            {"field": "rows", "headerName": "Строк", "valueFormatter": INT, **NUM_COL},
        ], defaultColDef={"sortable": True, "resizable": True, "flex": 1},
            dashGridOptions={"rowHeight": 32, "headerHeight": 36, "domLayout": "normal"},
            className="ag-theme-quartz", style={"height": "260px", "width": "100%", "--ag-font-family": FONT,
                                                "--ag-font-size": "12.5px",
                                                "--ag-header-background-color": COLORS["accent_bg"],
                                                "--ag-odd-row-background-color": "#F7F9F8",
                                                "--ag-wrapper-border-radius": "0px"}),
        dcc.Interval(id="rs-up-tick", interval=3000, disabled=True),
    ])


def build():
    return dmc.MantineProvider(
        theme={"primaryColor": "teal", "fontFamily": FONT, "headings": {"fontFamily": FONT}, "defaultRadius": 0},
        children=html.Div(style={"minHeight": "100vh", "backgroundColor": COLORS["page"], "padding": "18px 22px 40px",
                                 "fontFamily": FONT}, children=[
            dcc.Store(id="rs-version", data=0),
            dcc.Store(id="rs-search-sink"),
            dcc.Download(id="rs-download"),
            upload_modal(),
            header(),
            dcc.Loading(type="dot", color=COLORS["accent"], delay_show=300, children=html.Div(children=[
                html.Div(style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(190px, 1fr))",
                                "gap": "12px", "margin": "14px 0"},
                         children=[kpi(*k) for k in KPIS]),
                html.Div(style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(520px, 1fr))",
                                "gap": "12px", "marginBottom": "12px"}, children=[
                    panel("По месяцам", "Высота столбца — выручка нетто: себестоимость + валовая прибыль; ниже нуля — возвраты", "rs-months"),
                html.Div(style={**PANEL, "minWidth": 0}, children=[
                    dmc.Group(justify="space-between", align="flex-start", children=[
                        dmc.Stack(gap=0, children=[
                            dmc.Text("Динамика", fw=700, size="sm", c=COLORS["text"]),
                            dmc.Text(id="rs-days-sub", children=" ", size="xs", c=COLORS["muted"], mb=8),
                        ]),
                        dmc.SegmentedControl(id="rs-gran", value="day", size="xs", data=[
                            {"label": "Дни", "value": "day"}, {"label": "Недели", "value": "week"}]),
                    ]),
                    dcc.Graph(id="rs-days", config=PLOTLY_CONFIG, style={"height": "340px"}),
                ]),
                    panel("Топ-15 моделей", "По выручке нетто; подпись — валовая маржа", "rs-top", 460),
                    panel("Когда покупают", "Средняя выручка по дню недели и часу", "rs-heat", 460),
                ]),
            ])),
            grid_section(),
        ]),
    )


layout = build()
