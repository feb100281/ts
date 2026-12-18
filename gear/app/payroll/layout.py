# gear/app/payroll/layout.py
from __future__ import annotations

import dash_ag_grid as dag
import dash_mantine_components as dmc
from dash import dcc, html
from dash_iconify import DashIconify

from ..retail_sales.layout import LABEL, MONEY, NUM_COL, PANEL, PCT, field
from .config import APP_TITLE, COLORS, FONT, GROUPINGS, PLOTLY_CONFIG

P = "pr"                                        # префикс id

KPIS = [
    ("fot", "ФОТ", "solar:wallet-money-linear", COLORS["accent"]),
    ("net", "На руки", "solar:hand-money-linear", COLORS["accent_2"]),
    ("taxes", "Налоги и взносы", "solar:document-text-linear", COLORS["amber"]),
    ("people", "Сотрудников", "solar:users-group-rounded-linear", COLORS["blue"]),
    ("avg", "Средняя зарплата", "solar:chart-2-linear", COLORS["dark"]),
    ("leave", "Отпускные и больничные", "solar:sun-2-linear", COLORS["cost"]),
]

GRID_STYLE = {
    "--ag-font-family": FONT, "--ag-font-size": "13px",
    "--ag-header-background-color": COLORS["accent_bg"], "--ag-header-foreground-color": COLORS["dark"],
    "--ag-odd-row-background-color": "#F7F9F8", "--ag-row-hover-color": "#EAF3EF",
    "--ag-active-color": COLORS["accent"], "--ag-border-color": COLORS["border"],
    "--ag-row-border-color": COLORS["grid"], "--ag-wrapper-border-radius": "0px",
    "--ag-pinned-column-border": f"2px solid {COLORS['border']}",
}
GRID_OPTS = {"animateRows": False, "enableCellTextSelection": True, "ensureDomOrder": True, "rowHeight": 34,
             "headerHeight": 40, "floatingFiltersHeight": 34, "suppressDragLeaveHidesColumns": True}
DEFAULT_COL = {"sortable": True, "resizable": True, "filter": True, "floatingFilter": True, "minWidth": 90,
               "wrapHeaderText": True, "autoHeaderHeight": True}
PINNED = {"condition": "params.node.rowPinned",
          "style": {"backgroundColor": COLORS["accent_soft"], "fontWeight": 700,
                    "borderTop": f"2px solid {COLORS['accent']}"}}


def kpi(key, title, icon, accent):
    return html.Div(style={**PANEL, "padding": "14px 16px", "borderTop": f"3px solid {accent}", "minWidth": 0},
                    children=[
        dmc.Group(justify="space-between", align="center", wrap="nowrap", children=[
            dmc.Text(title, size="xs", fw=600, c=COLORS["muted"], tt="uppercase", style={"letterSpacing": ".05em"}),
            DashIconify(icon=icon, width=18, color=accent)]),
        dmc.Text(id=f"{P}-kpi-{key}", children="—", fw=800, style={"fontSize": "24px", "lineHeight": 1.2}, mt=6),
        dmc.Text(id=f"{P}-kpi-{key}-sub", children=" ", size="xs", c=COLORS["muted"], mt=2),
    ])


def panel(title, subtitle, gid, height=340):
    return html.Div(style={**PANEL, "minWidth": 0}, children=[
        dmc.Text(title, fw=700, size="sm"), dmc.Text(subtitle, size="xs", c=COLORS["muted"], mb=8),
        dcc.Graph(id=gid, config=PLOTLY_CONFIG, style={"height": f"{height}px"})])


def header():
    return html.Div(style={**PANEL, "borderTop": f"3px solid {COLORS['accent']}", "padding": "18px 20px"}, children=[
        dmc.Group(justify="space-between", align="flex-start", children=[
            dmc.Stack(gap=2, children=[
                dmc.Text("Дашборд · расчётные ведомости", size="xs", fw=600, c=COLORS["muted"], tt="uppercase",
                         style={"letterSpacing": ".08em"}),
                dmc.Text(APP_TITLE, fw=800, style={"fontSize": "26px", "letterSpacing": "-.01em"}),
                dmc.Text(id=f"{P}-subtitle", children=" ", size="sm", c=COLORS["muted"]),
            ]),
            dmc.Group(gap=8, children=[
                dmc.Button("Обновить", id=f"{P}-refresh", variant="default", size="sm",
                           leftSection=DashIconify(icon="solar:refresh-linear", width=16)),
                dmc.Button("Скачать Excel", id=f"{P}-export", color="teal", size="sm",
                           leftSection=DashIconify(icon="solar:download-minimalistic-linear", width=16)),
            ]),
        ]),
        dmc.Divider(my=14, color=COLORS["grid"]),
        html.Div(style={"display": "grid", "gridTemplateColumns": "minmax(220px,1fr) minmax(260px,1.2fr) auto auto",
                        "gap": "14px", "alignItems": "end"}, children=[
            field("Компания", dmc.Select(id=f"{P}-company", data=[], placeholder="Все компании", clearable=True,
                                         size="sm")),
            field("Период", dmc.MonthPickerInput(id=f"{P}-dates", type="range", valueFormat="MM.YYYY", size="sm",
                                                 leftSection=DashIconify(icon="solar:calendar-linear", width=15))),
            field("Быстрый выбор", dmc.SegmentedControl(id=f"{P}-preset", value="year", size="sm", data=[
                {"label": "Посл. месяц", "value": "month"}, {"label": "3 мес.", "value": "q"},
                {"label": "12 мес.", "value": "year"}, {"label": "Всё", "value": "all"}])),
            field("Валюта", dmc.SegmentedControl(id=f"{P}-currency", value="AMD", size="sm",
                                                 data=[{"label": "AMD", "value": "AMD"},
                                                       {"label": "RUB", "value": "RUB"}])),
            html.Div(style={"gridColumn": "1 / 3"}, children=field("Сотрудники", dmc.MultiSelect(
                id=f"{P}-people", data=[], value=[], placeholder="Все сотрудники — начните вводить фамилию",
                searchable=True, clearable=True, hidePickedOptions=True, maxDropdownHeight=320,
                nothingFoundMessage="Не найдено", size="sm",
                leftSection=DashIconify(icon="solar:user-linear", width=15)))),
        ]),
    ])


def overview():
    return html.Div(children=[
        html.Div(id=f"{P}-alert"),
        html.Div(style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(190px, 1fr))",
                        "gap": "12px", "margin": "14px 0"}, children=[kpi(*k) for k in KPIS]),
        html.Div(style={"display": "grid", "gridTemplateColumns": "repeat(auto-fit, minmax(520px, 1fr))",
                        "gap": "12px", "marginBottom": "12px"}, children=[
            panel("ФОТ по месяцам", "Высота столбца — ФОТ: на руки + налоги и взносы; линия — число сотрудников",
                  f"{P}-months"),
            panel("Средняя начисленная зарплата", "Начислено на одного сотрудника в месяц", f"{P}-avg"),
            panel("По подразделениям", "ФОТ по месяцам в разрезе подразделений", f"{P}-dept"),
            panel("Из чего состоит начисление", "Виды начислений за период", f"{P}-struct"),
        ]),
        html.Div(style=PANEL, children=[
            dmc.Group(justify="space-between", align="flex-end", mb=10, children=[
                dmc.Stack(gap=0, children=[
                    dmc.Text("Детализация", fw=700, size="sm"),
                    dmc.Text("Клик по заголовку — сортировка; строка под заголовком — фильтр; поиск — по всем колонкам.",
                             size="xs", c=COLORS["muted"])]),
                dmc.Group(gap=10, children=[
                    dmc.SegmentedControl(id=f"{P}-group", value="person", data=GROUPINGS, size="xs"),
                    dmc.TextInput(id=f"{P}-search", placeholder="Поиск: сотрудник, должность…", size="xs", w=260,
                                  leftSection=DashIconify(icon="solar:magnifer-linear", width=14), debounce=150)]),
            ]),
            dag.AgGrid(id=f"{P}-grid", rowData=[], columnDefs=[], defaultColDef=DEFAULT_COL,
                       getRowStyle={"styleConditions": [PINNED]},
                       dashGridOptions={**GRID_OPTS, "pagination": True, "paginationPageSize": 100,
                                        "pinnedBottomRowData": []},
                       className="ag-theme-quartz", style={"height": "600px", "width": "100%", **GRID_STYLE}),
        ]),
    ])


def upload_tab():
    return html.Div(style={"display": "grid", "gridTemplateColumns": "minmax(360px, 1fr) minmax(420px, 1.3fr)",
                           "gap": "12px", "marginTop": "14px"}, children=[
        html.Div(style=PANEL, children=[
            dmc.Text("Загрузить расчётную ведомость", fw=700, size="sm"),
            dmc.Text("Армения — «Расчётная ведомость (шахматка)» из 1С (.xls). Россия — два отчёта 1С:ЗУП за месяц: "
                     "«Расчётная ведомость» и «Проверка расчёта взносов» (.xlsx), выбирайте их вместе; можно сразу "
                     "несколько месяцев — файлы разложатся по месяцам сами. Месяц компании заменяется целиком. "
                     "После загрузки обновите мэн пак (шестерёнка).", size="xs", c=COLORS["muted"], mb=12),
            field("Компания", dmc.Select(id=f"{P}-up-company", data=[], placeholder="Выберите компанию", size="sm",
                                         searchable=True)),
            dcc.Upload(id=f"{P}-upload", multiple=True, accept=".xls,.xlsx", children=html.Div([
                DashIconify(icon="solar:upload-minimalistic-linear", width=28, color=COLORS["accent"]),
                dmc.Text("Перетащите файлы сюда или нажмите, чтобы выбрать", size="sm", fw=600, mt=6),
                dmc.Text("Можно сразу несколько месяцев", size="xs", c=COLORS["muted"]),
            ], style={"textAlign": "center"}), style={
                "marginTop": "14px", "padding": "26px 12px", "border": f"1.5px dashed {COLORS['accent']}",
                "backgroundColor": COLORS["accent_bg"], "cursor": "pointer"}),
            dcc.Loading(type="dot", color=COLORS["accent"], children=html.Div(id=f"{P}-up-result",
                                                                             style={"marginTop": "12px"})),
        ]),
        html.Div(style=PANEL, children=[
            dmc.Text("Загруженные месяцы", fw=700, size="sm", mb=8),
            dag.AgGrid(id=f"{P}-loaded", rowData=[], columnDefs=[
                {"field": "company", "headerName": "Компания", "minWidth": 200},
                {"field": "period", "headerName": "Месяц", "valueFormatter": LABEL("period"), "minWidth": 90},
                {"field": "people", "headerName": "Сотрудников", **NUM_COL, "minWidth": 100},
                {"field": "accrued", "headerName": "Начислено", "valueFormatter": MONEY, **NUM_COL},
                {"field": "income_tax", "headerName": "Подоходный налог", "valueFormatter": MONEY, **NUM_COL},
                {"field": "unmatched", "headerName": "Не сопоставлено", **NUM_COL, "minWidth": 110,
                 "cellStyle": {"styleConditions": [{"condition": "params.value > 0",
                                                    "style": {"color": COLORS["amber"], "fontWeight": 700}}]}},
                {"field": "source_file", "headerName": "Файл", "minWidth": 160},
            ], defaultColDef={**DEFAULT_COL, "floatingFilter": False}, dashGridOptions=GRID_OPTS,
                className="ag-theme-quartz", style={"height": "520px", "width": "100%", **GRID_STYLE}),
        ]),
    ])


def match_cols(positions: list[str]) -> list[dict]:
    """Колонки «Сопоставления»; список должностей — из справочника."""
    edit = {"backgroundColor": "#FFFBEB", "fontWeight": 600}
    return [
        {"field": "company", "headerName": "Компания", "minWidth": 170},
        {"field": "name_ru", "headerName": "ФИО в ведомости", "minWidth": 200, "pinned": "left"},
        {"field": "name_orig", "headerName": "Оригинал", "minWidth": 180},
        {"field": "months", "headerName": "Месяцев", **NUM_COL, "minWidth": 80},
        {"field": "last", "headerName": "Последний месяц", "valueFormatter": LABEL("last"), "minWidth": 100},
        {"field": "status", "headerName": "Статус", "minWidth": 120,
         "cellStyle": {"styleConditions": [{"condition": "params.value !== '✓'",
                                            "style": {"color": COLORS["amber"], "fontWeight": 700}},
                                           {"condition": "params.value === '✓'",
                                            "style": {"color": COLORS["accent"], "fontWeight": 700}}]}},
        {"field": "choice", "headerName": "Контрагент ✎", "editable": True, "minWidth": 300,
         "cellEditor": "agSelectCellEditor",
         "cellEditorParams": {"function": "sizeOptions(params)"},     # values из params.data.size_options
         "cellStyle": edit},
        {"field": "pos_ved", "headerName": "Должность в ведомости", "minWidth": 170},
        {"field": "pos", "headerName": "Должность (договор) ✎", "editable": True, "minWidth": 220,
         "cellEditor": "agSelectCellEditor", "cellEditorParams": {"values": [""] + list(positions)},
         "cellStyle": edit},
    ]


def match_tab():
    return html.Div(style={**PANEL, "marginTop": "14px"}, children=[
        dmc.Group(justify="space-between", align="flex-end", mb=10, children=[
            dmc.Stack(gap=0, children=[
                dmc.Text("Сопоставление с контрагентами", fw=700, size="sm"),
                dmc.Text("Сотрудник — контрагент с трудовым договором с компанией. Кликните в колонку "
                         "«Контрагент», выберите из списка и нажмите «Сохранить» — привязка применится ко всем месяцам "
                         "сотрудника. «Все сотрудники» — посмотреть и исправить уже сделанные привязки "
                         "(«— отвязать —» снимает привязку). Нет в списке — заведите контрагента и трудовой договор, "
                         "затем «Обновить». «Должность (договор)» — из справочника «Должности», сохраняется в "
                         "трудовой договор и показывается, если в ведомости должности нет.",
                         size="xs", c=COLORS["muted"], maw=900)]),
            dmc.Group(gap=8, children=[
                dmc.SegmentedControl(id=f"{P}-match-mode", value="todo", size="sm", data=[
                    {"label": "Не сопоставлены", "value": "todo"}, {"label": "Все сотрудники", "value": "all"}]),
                dmc.Button("Без должности (Excel)", id=f"{P}-nopos", variant="default", size="sm",
                           leftSection=DashIconify(icon="solar:download-minimalistic-linear", width=16)),
                dmc.Button("Найти автоматически", id=f"{P}-rematch", variant="default", size="sm",
                           leftSection=DashIconify(icon="solar:magic-stick-3-linear", width=16)),
                dmc.Button("Сохранить", id=f"{P}-save", color="teal", size="sm",
                           leftSection=DashIconify(icon="solar:diskette-linear", width=16)),
            ]),
        ]),
        html.Div(id=f"{P}-match-msg"),
        html.Div(id=f"{P}-rematch-msg"),
        dag.AgGrid(id=f"{P}-match", rowData=[], getRowId="params.data.rid", columnDefs=match_cols([]),
                   defaultColDef={**DEFAULT_COL, "floatingFilter": False},
                   dashGridOptions={**GRID_OPTS, "singleClickEdit": True, "stopEditingWhenCellsLoseFocus": True},
            className="ag-theme-quartz", style={"height": "520px", "width": "100%", **GRID_STYLE}),
    ])


def build():
    return dmc.MantineProvider(
        theme={"primaryColor": "teal", "fontFamily": FONT, "headings": {"fontFamily": FONT}, "defaultRadius": 0},
        children=html.Div(style={"minHeight": "100vh", "backgroundColor": COLORS["page"], "padding": "18px 22px 40px",
                                 "fontFamily": FONT}, children=[
            dcc.Store(id=f"{P}-version", data=0),
            dcc.Store(id=f"{P}-search-sink"),
            dcc.Store(id=f"{P}-options"),
            dcc.Store(id=f"{P}-picks", data={}),
            dcc.Store(id=f"{P}-bump-up", data=0),
            dcc.Store(id=f"{P}-bump-match", data=0),
            dcc.Store(id=f"{P}-bump-rematch", data=0),
            dcc.Download(id=f"{P}-download"),
            dcc.Download(id=f"{P}-nopos-dl"),
            header(),
            dmc.Tabs(id=f"{P}-tabs", value="overview", mt=14, color="teal", children=[
                dmc.TabsList(children=[
                    dmc.TabsTab("Обзор", value="overview",
                                leftSection=DashIconify(icon="solar:chart-square-linear", width=16)),
                    dmc.TabsTab(id=f"{P}-tab-match", children="Сопоставление", value="match", style={"display": "none"},
                                leftSection=DashIconify(icon="solar:link-round-linear", width=16)),
                    dmc.TabsTab("Загрузка ведомостей", value="upload", id=f"{P}-tab-upload", style={"display": "none"},
                                leftSection=DashIconify(icon="solar:upload-minimalistic-linear", width=16)),
                ]),
                dmc.TabsPanel(dcc.Loading(type="dot", color=COLORS["accent"], delay_show=300,
                                          children=overview()), value="overview"),
                dmc.TabsPanel(html.Div(id=f"{P}-match-wrap", style={"display": "none"}, children=match_tab()),
                              value="match"),
                dmc.TabsPanel(html.Div(id=f"{P}-upload-wrap", style={"display": "none"}, children=upload_tab()),
                              value="upload"),
            ]),
        ]),
    )


layout = build()
