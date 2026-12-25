# gear/app/am_ops/callbacks.py
from __future__ import annotations

import io
import json

import pandas as pd
import dash_mantine_components as dmc
from dash import Input, Output, State, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..retail_sales.data import names_ru
from . import charts, data
from .config import COLORS, DIM_LABEL, LOW_DAYS, SLICERS
from .layout import PANEL, assort_cols, period_cols, seller_cols, stock_cols

STATUS_LABEL = {"ok": "В норме", "low": "Заканчивается", "out": "Нет в наличии", "dead": "Залежалось"}


def _n(v, digits: int = 0) -> str:
    if v is None or pd.isna(v):
        return "—"
    return f"{v:,.{digits}f}".replace(",", " ").replace(".", ",")


def _money(v, cur: str) -> str:
    if v is None or pd.isna(v):
        return "—"
    a = abs(v)
    if a >= 1e9:
        return f"{_n(v / 1e9, 2)} млрд {cur}"
    if a >= 1e6:
        return f"{_n(v / 1e6, 1)} млн {cur}"
    return f"{_n(v)} {cur}"


def _pct(v) -> str:
    return "—" if v is None or pd.isna(v) else f"{_n(v, 1)}%"


def _delta(v, good_up: bool = True):
    """▲ 12,3% зелёным / ▼ красным; для возвратов и скидок рост — плохо."""
    if v is None or pd.isna(v):
        return "", {}
    up = v >= 0
    good = up == good_up
    return (f"{'▲' if up else '▼'} {_n(abs(v), 1)}%",
            {"color": COLORS["accent"] if good else COLORS["returns"], "fontSize": "12px", "fontWeight": 700})


def _dt(v, fmt="%d.%m.%Y %H:%M") -> str:
    if v is None or pd.isna(v):
        return "—"
    t = pd.Timestamp(v)
    if t.tzinfo is not None:
        t = t.tz_convert("Europe/Moscow")
    return t.strftime(fmt)


def _rows(df: pd.DataFrame) -> list[dict]:
    out = df.copy()
    num = out.select_dtypes("number").columns
    out[num] = out[num].round(2)
    for c in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[c]):
            out[c] = out[c].dt.strftime("%Y-%m-%d")
    return out.astype(object).where(out.notna(), None).to_dict("records")


def _lang(x: pd.DataFrame, lang):
    if lang != "ru" or x.empty or "name" not in x:
        return x
    mp = names_ru()
    return x.assign(name=x["name"].map(mp).fillna(x["name"])) if mp else x


def _total_row(g: pd.DataFrame, key: str, label: str = "Итого") -> list[dict]:
    if g.empty:
        return []
    t = {key: label}
    for c in ("rev", "profit", "qty", "qty_ret", "ret", "sale", "checks", "on_hand", "stock_cost", "disc", "list_vat",
              "cogs", "disc_man", "stock_retail", "sold_28", "sold_90"):
        if c in g:
            t[c] = round(float(g[c].sum()), 2)
    if "rev" in t:
        t["share"] = 100.0
        t["margin"] = t["profit"] / t["rev"] * 100 if t.get("rev") and "profit" in t else None
    if "ret" in t and t.get("sale"):
        t["ret_pct"] = t["ret"] / t["sale"] * 100
    if "disc" in t and t.get("list_vat"):
        t["disc_pct"] = t["disc"] / t["list_vat"] * 100
    if "sold_28" in g and "on_hand" in t and g["sold_28"].sum() > 0:
        t["cover"] = t["on_hand"] / (g["sold_28"].sum() / 28)
    return [t]


def _xlsx(rows: list[dict], cols: list[dict], title: str, subtitle: str, name: str):
    """Таблица в оформлении управленческого пакета: зелёная шапка, зебра, итоги, форматы чисел."""
    from openpyxl import Workbook
    from gear.app.daily_sales.assistant.excel import _write_table
    from gear.management.commands import mp
    cols = [c for c in cols if c.get("field")]
    kinds = []
    for c in cols:
        vf = str((c.get("valueFormatter") or {}).get("function", ""))
        kinds.append("pct" if "'%'" in vf else "days" if "дн" in vf else "dec" if "toFixed(2)" in vf
                     else "date" if "reverse" in vf else "days" if "продавался" in vf else "num" if c.get("type") == "rightAligned" else "text")
    unit = {"cost_unit", "retail_price", "avg_price", "avg_check", "per_day", "days"}   # не суммируются в итоге
    kinds = ["unit" if c["field"] in unit and k == "num" else k for c, k in zip(cols, kinds)]
    fmt = {"pct": mp.FMT_PCT, "days": "#,##0", "dec": "#,##0.00", "num": mp.FMT_MONEY, "unit": "#,##0"}
    data_rows = []
    for r in rows or []:
        out = []
        for c, k in zip(cols, kinds):
            v = r.get(c["field"])
            if v is None or v == "":
                out.append(None)
            elif k == "date":
                out.append(".".join(reversed(str(v)[:10].split("-"))))
            elif k in fmt:
                try:
                    out.append(float(v))
                except (TypeError, ValueError):
                    out.append(None)
            else:
                out.append(str(v))
        data_rows.append(out)
    wb = Workbook()
    ws = wb.active
    ws.title = name[:31]
    pinned = sum(1 for c in cols if c.get("pinned") == "left") or 1
    _write_table(ws, mp, title, subtitle, f"Строк: {len(data_rows):,}".replace(",", " "),
                 [c.get("headerName", c["field"]) for c in cols], data_rows, totals=True, freeze_cols=pinned,
                 col_formats={i: fmt[k] for i, k in enumerate(kinds) if k in fmt}, header_max=16)
    buf = io.BytesIO()
    wb.save(buf)
    return dcc.send_bytes(buf.getvalue(), f"{name}.xlsx")


WD = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]


def _chip(v, label: str, good_up: bool = True):
    t, st = _delta(v, good_up)
    if not t:
        return html.Span()
    return html.Span([html.Span(t, style=st), html.Span(f" {label}", style={"color": COLORS["muted"],
                                                                             "fontSize": "12px"})],
                     style={"marginRight": "12px", "whiteSpace": "nowrap"})


def _line(label: str, value: str, extra=None):
    return html.Div(style={"display": "flex", "justifyContent": "space-between", "gap": "8px",
                           "borderBottom": f"1px solid {COLORS['grid']}", "padding": "5px 0"}, children=[
        html.Span(label, style={"color": COLORS["muted"], "fontSize": "12.5px"}),
        html.Span([html.Span(value, style={"fontWeight": 700, "fontSize": "13px"}), extra or html.Span()]),
    ])


def _leaders(items) -> str:
    return " · ".join(f"{k} {v:.0f}%" for k, v in items) if items else "—"


def _card(title: str, sub: str, accent: str, k: dict, chips: list, prev: dict, cur: str):
    dd = lambda key, up=True: _chip(data.delta(k.get(key), prev.get(key)), "", up) if prev else html.Span()
    return html.Div(style={**PANEL, "borderTop": f"3px solid {accent}", "minWidth": 0}, children=[
        dmc.Group(justify="space-between", align="flex-start", children=[
            dmc.Stack(gap=0, children=[
                dmc.Text(title, fw=700, size="sm", c=COLORS["text"]),
                dmc.Text(sub, size="xs", c=COLORS["muted"]),
            ]),
        ]),
        dmc.Text(_money(k.get("rev"), cur), fw=800, style={"fontSize": "28px", "lineHeight": 1.25}, mt=6),
        dmc.Text("выручка без НДС", size="xs", c=COLORS["muted"]),
        html.Div(chips, style={"margin": "8px 0 10px"}),
        _line("Чеков", _n(k.get("checks")), dd("checks")),
        _line("Средний чек с НДС", _money(k.get("avg_check"), cur), dd("avg_check")),
        _line("Шт в чеке", _n(k.get("upt"), 2), dd("upt")),
        _line("Валовая маржа", _pct(k.get("margin"))),
        _line("Скидка от цены", _pct(k.get("disc_pct"))),
        _line("Возвраты", _pct(k.get("ret_pct"))),
        html.Div(style={"marginTop": "10px"}, children=[
            dmc.Text("Покупают больше всего", size="xs", fw=700, c=COLORS["muted"], tt="uppercase",
                     style={"letterSpacing": ".05em"}),
            dmc.Text(f"Бренды: {_leaders(k.get('brands'))}", size="xs", mt=4),
            dmc.Text(f"TG: {_leaders(k.get('tgs'))}", size="xs", mt=2),
        ]),
    ])


MONTHS_FULL = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
               "ноябрь", "декабрь"]


_frames: dict = {}


def _cached(kind: str, params: dict, build):
    """Последние таблицы по параметрам: страницы листаются без пересчёта."""
    key = (kind, json.dumps(params, sort_keys=True, default=str), id(data.load()["sales"]))
    if key not in _frames:
        if len(_frames) > 8:
            _frames.pop(next(iter(_frames)))
        _frames[key] = build()
    return _frames[key]


def _assort_frame(p: dict) -> pd.DataFrame:
    def build():
        c = data.load()
        x = data.prepare(c["sales"], p["stores"], p["sl"], p.get("d1"), p.get("d2"), p["cur"])
        st = data.prepare_stock(c["stock"], p["stores"], p["sl"], p["cur"])
        dim, lvl = p["dim"], p["lvl"]
        keys = {"dim": [dim], "article": ["article"], "sku": ["article", "size"]}[lvl]
        g = data.with_stock(data.grouped(x, keys), st, keys)
        if lvl != "dim":
            info = st.groupby(keys).agg(name_st=("name", "first"), brand_st=("brand", "first")).reset_index()
            first = (x.groupby(keys).agg(name=("name", "first"), brand=("brand", "first")).reset_index()
                     if not x.empty else pd.DataFrame(columns=keys + ["name", "brand"]))
            g = g.drop(columns=[c for c in ("name", "brand") if c in g]).merge(first, on=keys, how="left")
            g = g.merge(info, on=keys, how="left")
            g["name"] = g["name"].fillna(g.pop("name_st"))
            g["brand"] = g["brand"].fillna(g.pop("brand_st"))
            g = _lang(g, p.get("lang"))
        if not g.empty:
            g = g[(g["rev"] != 0) | (g["on_hand"].fillna(0) != 0)]
        cols = keys + [c for c in ("name", "brand") if c in g and c not in keys] + [
            c for c in ("rev", "share", "profit", "margin", "qty", "avg_price", "disc_pct", "ret", "ret_pct", "checks",
                        "on_hand", "stock_cost", "cover", "sale", "list_vat", "disc") if c in g]
        return g[cols].reset_index(drop=True)
    return _cached("as", p, build)


def _stock_frame(p: dict) -> pd.DataFrame:
    def build():
        st = data.prepare_stock(data.load()["stock"], p["stores"], p["sl"], p["cur"])
        base = st if p["slvl"] == "sku" else data.stock_by_article(st)
        flt = p["flt"]
        rows = base if flt == "all" else base[base["status"] == flt]
        rows = _lang(rows.assign(status_label=rows["status"].map(STATUS_LABEL)), p.get("lang"))
        sort = {"low": "cover", "out": "sold_28", "dead": "stock_cost"}.get(flt, "on_hand")
        rows = rows.sort_values(sort, ascending=(sort == "cover"), na_position="last")
        cols = ["store", "article", "size", "name", "brand", "tg", "collection", "status_label", "on_hand",
                "sold_28", "sold_90", "cover", "last_sale", "nosale_days", "quiet_days", "cost_unit", "retail_price", "stock_cost",
                "stock_retail"]
        return rows[cols].reset_index(drop=True)
    return _cached("st", p, build)


def _tab(current, own: str):
    """Считаем только открытую вкладку: остальные пересчитаются, когда на них перейдут."""
    if current is not None and current != own:
        raise PreventUpdate


def register(app):
    slicer_ids = [f"ao-f-{c}" for c in SLICERS]

    # ── данные и фильтры ────────────────────────────────────────────────────
    @app.callback(
        Output("ao-stores", "data"),
        *[Output(i, "data") for i in slicer_ids],
        Output("ao-status", "children"), Output("ao-status", "color"), Output("ao-status-sub", "children"),
        Output("ao-version", "data"),
        Input("ao-refresh", "n_clicks"),
        State("ao-version", "data"),
    )
    def refresh(n, version):
        c = data.load(force=bool(n))
        s, info = c["sales"], c["sync"]
        if not info or not info.get("last"):
            status, color, sub = "Данных ещё нет", "gray", "Первая загрузка из хранилища ещё не проходила"
        else:
            last, latest = info["last"], info["latest"]
            status = f"Чеки по {_dt(last['data_to'], '%d.%m.%Y %H:%M')} (Ереван)"
            color = "teal"
            sub = (f"Загружено к нам {_dt(last['finished_at'])} МСК · последний обмен 1С с хранилищем "
                   f"{_dt(last['last_package'])} МСК")
            if latest and latest.get("ok") is False:
                color = "red"
                sub += f" · последняя загрузка с ошибкой: {str(latest.get('message') or '')[:120]}"
        return (data.options(s, "store"), *[data.options(s, col) for col in SLICERS], status, color, sub,
                (version or 0) + 1)

    @app.callback(
        Output("ao-dates", "value"), Output("ao-dates", "minDate"), Output("ao-dates", "maxDate"),
        Input("ao-preset", "value"), Input("ao-version", "data"),
    )
    def preset(p, _v):
        lo, hi = data.bounds(data.load()["sales"])
        if hi is None:
            return [None, None], None, None
        h = pd.Timestamp(hi)
        start = {
            "day": h, "w": h - pd.Timedelta(days=6), "mtd": h.replace(day=1),
            "pm": (h.replace(day=1) - pd.Timedelta(days=1)).replace(day=1),
            "q": (h - pd.DateOffset(months=2)).replace(day=1), "y": (h - pd.DateOffset(months=11)).replace(day=1),
        }.get(p, pd.Timestamp(lo))
        end = h.replace(day=1) - pd.Timedelta(days=1) if p == "pm" else h
        start = max(start, pd.Timestamp(lo))
        return [start.date().isoformat(), end.date().isoformat()], lo.isoformat(), hi.isoformat()

    common = [Input("ao-stores", "value"), Input("ao-dates", "value"), Input("ao-cur", "value"),
              *[Input(i, "value") for i in slicer_ids], Input("ao-version", "data")]

    def _args(stores, dates, cur, *rest):
        sl = dict(zip(SLICERS, rest[:len(SLICERS)]))
        d1, d2 = (list(dates or []) + [None, None])[:2]
        return stores or [], sl, d1, d2, cur or "AMD"

    def _sales(stores, sl, d1, d2, cur):
        return data.prepare(data.load()["sales"], stores, sl, d1, d2, cur)

    # ── сводка ──────────────────────────────────────────────────────────────
    @app.callback(Output("ao-sum-head", "children"), Output("ao-sum-cards", "children"),
                  Output("ao-sum-months", "figure"), Output("ao-sum-weeks", "figure"),
                  Output("ao-sum-mtab", "rowData"), Output("ao-sum-mtab", "columnDefs"),
                  Output("ao-sum-wtab", "rowData"), Output("ao-sum-wtab", "columnDefs"),
                  *common, Input("ao-tabs", "value"))
    def summary(*a):
        _tab(a[-1], "summary")
        stores, sl, _d1, _d2, cur = _args(*a[:-1])
        x = data.prepare(data.load()["sales"], stores, sl, None, None, cur)
        sm = data.summary(x)
        if not sm:
            return "Данных ещё нет", [], charts.empty(), charts.empty(), [], period_cols("Месяц", cur), [], \
                period_cols("Неделя", cur)
        last = sm["last"]
        f = lambda t: f"{t:%d.%m}"
        dk, dp = sm["day"], sm["day_prev"]
        avg4 = data.delta(dk["rev"], sm["day_avg4"])
        cards = [
            _card(f"Последний день · {last:%d.%m.%Y}, {WD[last.weekday()]}",
                  f"Сравнение: тот же день прошлой недели ({f(last - pd.Timedelta(days=7))}) и среднее 4 таких дней",
                  COLORS["accent"], dk,
                  [_chip(data.delta(dk["rev"], dp["rev"]), f"к {f(last - pd.Timedelta(days=7))}"),
                   _chip(avg4, "к среднему за 4 недели")], dp, cur),
            _card(f"Неделя · {f(sm['week_range'][0])}–{sm['week_range'][1]:%d.%m.%Y}",
                  "Последняя полная неделя пн–вс против предыдущей", COLORS["blue"], sm["week"],
                  [_chip(data.delta(sm["week"]["rev"], sm["week_prev"]["rev"]), "к прошлой неделе")],
                  sm["week_prev"], cur),
            _card(f"Месяц · {MONTHS_FULL[last.month - 1]} {last.year}, 1–{last.day}",
                  f"Против тех же дней прошлого месяца ({f(sm['month_prev_range'][0])}–"
                  f"{f(sm['month_prev_range'][1])})", COLORS["amber"], sm["month"],
                  [_chip(data.delta(sm["month"]["rev"], sm["month_prev"]["rev"]), "к тем же дням")],
                  sm["month_prev"], cur),
        ]
        m = data.by_month(x).tail(12)
        partial = last < (m["month"].iloc[-1] + pd.offsets.MonthEnd(0)) if len(m) else False
        w = data.by_week(x).tail(12)
        mt = m.tail(6).iloc[::-1].assign(label=lambda t: [f"{MONTHS_FULL[d.month - 1]} {d.year}" for d in t["month"]])
        mt.loc[mt.index[0], "label"] = mt["label"].iloc[0] + (f" (1–{last.day})" if partial else "")
        wk = w.tail(8).copy()
        wk_rows = data.weeks_table(x, wk["week"]) if not wk.empty else pd.DataFrame()
        head = (f"Продажи по {last:%d.%m.%Y} включительно · выручка без НДС · фильтры магазина и разрезов из шапки "
                f"применяются, период — нет")
        return (head, cards, charts.months_chart(m, cur, partial_last=partial), charts.weeks_chart(w, cur),
                _rows(mt.drop(columns=["month"])), period_cols("Месяц", cur),
                _rows(wk_rows), period_cols("Неделя", cur))

    # ── обзор ───────────────────────────────────────────────────────────────
    kpi_ids = ["rev", "profit", "checks", "qty", "disc", "ret"]
    kpi_out = []
    for k in kpi_ids:
        kpi_out += [Output(f"ao-k-{k}", "children"), Output(f"ao-k-{k}-sub", "children"),
                    Output(f"ao-k-{k}-d", "children"), Output(f"ao-k-{k}-d", "style")]

    @app.callback(*kpi_out, Output("ao-subtitle", "children"), Output("ao-heat", "figure"),
                  Output("ao-top", "figure"), *common, Input("ao-lang", "value"), Input("ao-tabs", "value"))
    def overview(*a):
        _tab(a[-1], "overview")
        a = a[:-1]
        lang = a[-1]
        stores, sl, d1, d2, cur = _args(*a[:-1])
        all_s = data.load()["sales"]
        x = _sales(stores, sl, d1, d2, cur)
        p1, p2 = data.prev_range(d1, d2)
        k = data.kpis(x)
        kp = data.kpis(data.prepare(all_s, stores, sl, p1, p2, cur)) if p1 else {}
        dl = lambda key, up=True: _delta(data.delta(k[key], kp.get(key)), up)
        out = []
        for val, sub, dkey, up in [
            (_money(k["rev"], cur), f"С НДС {_money(x['gross_vat'].sum(), cur)}", "rev", True),
            (_money(k["profit"], cur), f"Маржа {_pct(k['margin'])}"
             + ("" if k["cost_known"] is None or k["cost_known"] >= 99 else f" · себест. есть у {_n(k['cost_known'])}% строк"),
             "profit", True),
            (_n(k["checks"]), f"Средний чек {_money(k['avg_check'], cur)} с НДС", "checks", True),
            (_n(k["qty"]), f"В чеке в среднем {_n(k['upt'], 2)} шт", "qty", True),
            (_money(k["disc"], cur), f"{_pct(k['disc_pct'])} от цены · ручные {_money(k['disc_man'], cur)}", "disc", False),
            (_money(k["ret"], cur), f"{_pct(k['ret_pct'])} от продаж", "ret", False),
        ]:
            t, st = dl(dkey, up)
            out += [val, sub, t, st]
        fmt = lambda d: pd.Timestamp(d).strftime("%d.%m.%Y") if d else "…"
        lo, hi = data.bounds(all_s)
        if hi is None:
            subtitle = "Данных ещё нет — после первой загрузки из хранилища здесь появятся продажи"
        else:
            subtitle = (f"{fmt(d1)} — {fmt(d2)} · ▲▼ — к периоду {fmt(p1)} — {fmt(p2)} · выручка без НДС 20%"
                        if p1 else f"{fmt(d1)} — {fmt(d2)}")
        top = _lang(data.grouped(x, ["article"]), lang)
        return (*out, subtitle, charts.heatmap(data.heat(x), cur), charts.top_articles(top, cur))

    @app.callback(Output("ao-dyn", "figure"), Output("ao-dyn-sub", "children"), *common, Input("ao-gran", "value"),
                  Input("ao-tabs", "value"))
    def dynamics(*a):
        _tab(a[-1], "overview")
        a = a[:-1]
        gran = a[-1]
        x = _sales(*_args(*a[:-1]))
        if gran == "week":
            return (charts.weeks_chart(data.by_week(x), a[2] or "AMD"),
                    "Выручка по неделям (пн–вс); светлые — неполные недели; в подсказке — прирост и чеки")
        if gran == "month":
            m = data.by_month(x)
            partial = bool(len(m)) and x["d"].max() < (m["month"].iloc[-1] + pd.offsets.MonthEnd(0))
            return (charts.months_chart(m, a[2] or "AMD", partial_last=partial),
                    "Выручка по месяцам; светлый — неполный месяц; в подсказке — прирост, чеки, скидка")
        return charts.days(data.by_day(x), a[2] or "AMD"), "Выручка за день и среднее за 7 дней"

    @app.callback(Output("ao-ov-tree", "figure"), *common, Input("ao-ov-dim", "value"), Input("ao-tabs", "value"))
    def ov_tree(*a):
        _tab(a[-1], "overview")
        a = a[:-1]
        dim = a[-1] or "tg"
        stores, sl, d1, d2, cur = _args(*a[:-1])
        g = data.grouped(_sales(stores, sl, d1, d2, cur), [dim])
        return charts.treemap(g, DIM_LABEL.get(dim, dim), cur)

    # ── ассортимент ─────────────────────────────────────────────────────────
    @app.callback(Output("ao-tree", "figure"), Output("ao-svs", "figure"),
                  Output("ao-grid-as", "columnDefs"), Output("ao-grid-as", "dashGridOptions"),
                  Output("ao-grid-as-params", "data"),
                  *common, Input("ao-dim", "value"), Input("ao-lvl", "value"), Input("ao-lang", "value"),
                  Input("ao-tabs", "value"), State("ao-grid-as", "dashGridOptions"))
    def assort(*a):
        _tab(a[-2], "assort")
        a = a[:-2] + a[-1:]
        dim, lvl, lang, opts = a[-4] or "brand", a[-3] or "dim", a[-2], a[-1]
        stores, sl, d1, d2, cur = _args(*a[:-4])
        params = {"stores": stores, "sl": sl, "d1": d1, "d2": d2, "cur": cur, "dim": dim, "lvl": lvl,
                  "lang": lang, "v": a[len(SLICERS) + 3]}
        g = _assort_frame(params)
        x = _sales(stores, sl, d1, d2, cur)
        st = data.prepare_stock(data.load()["stock"], stores, sl, cur)
        g_dim = g if lvl == "dim" else data.with_stock(data.grouped(x, [dim]), st, [dim])
        opts = dict(opts or {})
        opts["pinnedBottomRowData"] = _total_row(g, g.columns[0] if len(g.columns) else "article")
        return (charts.treemap(g_dim, DIM_LABEL.get(dim, dim), cur),
                charts.share_vs_stock(g_dim, DIM_LABEL.get(dim, dim)), assort_cols(lvl, dim, cur), opts, params)

    # ── остатки ─────────────────────────────────────────────────────────────
    s_out = []
    for k in ("cost", "retail", "qty", "cover", "low", "dead"):
        s_out += [Output(f"ao-s-{k}", "children"), Output(f"ao-s-{k}-sub", "children")]

    @app.callback(*s_out, Output("ao-st-bar", "figure"), Output("ao-st-status", "figure"),
                  Output("ao-grid-st", "columnDefs"), Output("ao-grid-st", "dashGridOptions"),
                  Output("ao-grid-st-params", "data"),
                  *common, Input("ao-st-dim", "value"), Input("ao-st-filter", "value"), Input("ao-lang", "value"),
                  Input("ao-st-lvl", "value"), Input("ao-tabs", "value"), State("ao-grid-st", "dashGridOptions"))
    def stock(*a):
        _tab(a[-2], "stock")
        slvl = a[-3] or "article"
        a = a[:-3] + a[-1:]
        dim, flt, lang, opts = a[-4] or "tg", a[-3] or "all", a[-2], a[-1]
        stores, sl, _d1, _d2, cur = _args(*a[:-4])
        st = data.prepare_stock(data.load()["stock"], stores, sl, cur)
        k = data.stock_kpis(st)
        k["ok"] = int((st["status"] == "ok").sum())
        out = [
            _money(k["cost"], cur), f"{_n(k['skus'])} позиций с остатком"
            + (f" · без себестоимости {_n(k['no_cost'])}" if k["no_cost"] else ""),
            _money(k["retail"], cur), "По действующим розничным ценам, с НДС",
            _n(k["qty"]), "На всех выбранных складах и магазинах",
            "—" if k["cover"] is None else f"{_n(k['cover'])} дн", "При продажах последних 28 дней",
            _n(k["low"]), f"Меньше чем на {LOW_DAYS} дней · нет в наличии {_n(k['out'])}",
            _n(k["dead"]), f"Нет продаж 90 дней · {_money(k['dead_cost'], cur)}",
        ]
        if st.empty:
            gd = pd.DataFrame()
        else:
            gd = st.assign(dead_cost=st["stock_cost"].where(st["status"] == "dead", 0.0)).groupby(dim).agg(
                stock_cost=("stock_cost", "sum"), on_hand=("on_hand", "sum"), sold_28=("sold_28", "sum"),
                dead_cost=("dead_cost", "sum")).reset_index()
            daily = gd["sold_28"] / 28
            gd["cover"] = (gd["on_hand"].clip(lower=0) / daily).where(daily > 0)
        params = {"stores": stores, "sl": sl, "cur": cur, "flt": flt, "slvl": slvl, "lang": lang,
                  "v": a[len(SLICERS) + 3]}
        rows = _stock_frame(params)
        opts = dict(opts or {})
        opts["pinnedBottomRowData"] = _total_row(rows, "store")
        sc = stock_cols(cur)
        if flt != "all":
            sc = [{**c, "sort": None} if c.get("sort") else c for c in sc]
        return (*out, charts.stock_by_dim(gd, cur), charts.stock_status(k), sc, opts, params)

    # ── страницы больших таблиц: отдаём по 100 строк по запросу таблицы ──────
    frames = {"ao-grid-as": (_assort_frame, ["article", "name", "brand", "size", *DIM_LABEL]),
              "ao-grid-st": (_stock_frame, ["store", "article", "size", "name", "brand", "tg", "collection",
                                            "status_label"])}
    for gid, (frame, search_cols) in frames.items():
        def _rows_page(req, params, search, _frame=frame, _cols=search_cols):
            if not params:
                return {"rowData": [], "rowCount": 0}
            df = data.apply_request(_frame(params), req, search, _cols)
            part, total = data.page(df, req)
            return {"rowData": _rows(part), "rowCount": total}

        app.callback(Output(gid, "getRowsResponse"), Input(gid, "getRowsRequest"),
                     State(f"{gid}-params", "data"), State(f"{gid}-search", "value"))(_rows_page)

        app.clientside_callback(
            """function(p, s){ if (window.dash_ag_grid && dash_ag_grid.getApi) { try {
                dash_ag_grid.getApi('%s').purgeInfiniteCache(); } catch(e){} }
                return window.dash_clientside.no_update; }""" % gid,
            Output(f"{gid}-sink", "data"), Input(f"{gid}-params", "data"), Input(f"{gid}-search", "value"),
        )

    # ── продавцы ────────────────────────────────────────────────────────────
    @app.callback(Output("ao-sel-chart", "figure"), Output("ao-grid-sel", "rowData"),
                  Output("ao-grid-sel", "columnDefs"), *common, Input("ao-tabs", "value"))
    def sellers(*a):
        _tab(a[-1], "sellers")
        a = a[:-1]
        stores, sl, d1, d2, cur = _args(*a)
        g = data.sellers(_sales(stores, sl, d1, d2, cur))
        return charts.sellers(g, cur), _rows(g) if not g.empty else [], seller_cols(cur)

    # ── покупатели и оплаты ─────────────────────────────────────────────────
    c_out = []
    for k in ("share", "cust", "repeat", "avg", "bonus"):
        c_out += [Output(f"ao-c-{k}", "children"), Output(f"ao-c-{k}-sub", "children")]

    @app.callback(*c_out, Output("ao-pay", "figure"), Output("ao-pay-share", "figure"), Output("ao-cust-m", "figure"),
                  *common, Input("ao-pay-gran", "value"), Input("ao-tabs", "value"))
    def customers(*a):
        _tab(a[-1], "cust")
        a = a[:-1]
        gran = a[-1] or "week"
        stores, sl, d1, d2, cur = _args(*a[:-1])
        c = data.load()
        x = _sales(stores, sl, d1, d2, cur)
        cu = data.customers(x, c["sales"])
        pay = data.prepare_pay(c["pay"], stores, d1, d2, cur)
        pv = data.payments(pay, gran)
        out = [
            _pct(cu["loyal_share"]), f"{_n(cu['loyal_checks'])} из {_n(cu['checks'])} чеков · "
                                     f"{_pct(cu['loyal_rev_share'])} выручки",
            _n(cu["customers"]), "Уникальные покупатели по карте за период",
            _pct(cu["repeat_share"]), f"{_n(cu['repeat'])} покупателей сделали 2+ покупки за период",
            _money(cu["avg_loyal"], cur), f"Без карты {_money(cu['avg_other'], cur)} · с НДС",
            _money(x["bonus"].sum(), cur), "Списано бонусов в чеках периода",
        ]
        return (*out, charts.payments(pv, cur, gran), charts.pay_share(pv), charts.customers_monthly(cu["monthly"]))

    # ── поиск (в браузере) и выгрузка в Excel ───────────────────────────────
    # поиск в таблице продавцов — в браузере; в больших таблицах — на сервере (см. выше)
    app.clientside_callback(
        """function(v){ if (window.dash_ag_grid && dash_ag_grid.getApi) { try {
            dash_ag_grid.getApi('ao-grid-sel').setGridOption('quickFilterText', v || ''); } catch(e){} }
            return window.dash_clientside.no_update; }""",
        Output("ao-grid-sel-sink", "data"), Input("ao-grid-sel-search", "value"),
    )

    def _sub(title, dates, cur, stores):
        d1, d2 = (list(dates or []) + [None, None])[:2]
        fmt = lambda d: pd.Timestamp(d).strftime("%d.%m.%Y") if d else "…"
        period = "текущий остаток" if title == "Остатки" else f"{fmt(d1)} — {fmt(d2)}"
        return (f"{', '.join(stores) if stores else 'Все магазины'} · {period} · суммы в {cur or 'AMD'} · "
                f"сформировано {pd.Timestamp.now(tz='Europe/Moscow'):%d.%m.%Y %H:%M}")

    for gid, (title, name) in {"ao-grid-as": ("Ассортимент", "Армения_ассортимент"),
                               "ao-grid-st": ("Остатки", "Армения_остатки")}.items():
        def _export_srv(n, params, fmodel, search, cols, dates, cur, stores, _gid=gid, _title=title, _name=name):
            if not n or not params:
                return no_update
            frame, scols = frames[_gid]
            df = data.apply_request(frame(params), {"filterModel": fmodel or {}}, search, scols)
            return _xlsx(_rows(df), cols, f"Армения · {_title}", _sub(_title, dates, cur, stores), _name)

        app.callback(Output(f"{gid}-dl", "data"), Input(f"{gid}-x", "n_clicks"), State(f"{gid}-params", "data"),
                     State(gid, "filterModel"), State(f"{gid}-search", "value"), State(gid, "columnDefs"),
                     State("ao-dates", "value"), State("ao-cur", "value"), State("ao-stores", "value"),
                     prevent_initial_call=True)(_export_srv)

    @app.callback(Output("ao-grid-sel-dl", "data"), Input("ao-grid-sel-x", "n_clicks"),
                  State("ao-grid-sel", "virtualRowData"), State("ao-grid-sel", "columnDefs"),
                  State("ao-dates", "value"), State("ao-cur", "value"), State("ao-stores", "value"),
                  prevent_initial_call=True)
    def _export_sel(n, rows, cols, dates, cur, stores):
        if not n:
            return no_update
        return _xlsx(rows, cols, "Армения · Продавцы", _sub("Продавцы", dates, cur, stores), "Армения_продавцы")
