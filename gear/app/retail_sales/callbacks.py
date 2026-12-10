# gear/app/retail_sales/callbacks.py
from __future__ import annotations

from datetime import date

import pandas as pd
from dash import Input, Output, State, dcc, no_update

from . import charts, data, export
from .layout import column_defs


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


def _rows(df: pd.DataFrame) -> list[dict]:
    out = df.copy()
    for c in ("d", "last", "month"):
        if c in out:
            out[c] = out[c].dt.strftime("%Y-%m-%d")
    return out.replace({float("nan"): None}).to_dict("records")


def _period_text(d1, d2) -> str:
    f = lambda d: pd.Timestamp(d).strftime("%d.%m.%Y") if d else "…"
    return f"{f(d1)} — {f(d2)}"


def register(app):

    @app.callback(
        Output("rs-company", "data"),
        Output("rs-version", "data"),
        Input("rs-refresh", "n_clicks"),
        State("rs-version", "data"),
    )
    def refresh(n, version):
        df = data.load(force=bool(n))
        comp = (df[["owner_id", "company"]].drop_duplicates().sort_values("company")
                if not df.empty else pd.DataFrame(columns=["owner_id", "company"]))
        opts = [{"value": str(int(r.owner_id)), "label": r.company} for r in comp.itertuples(index=False)]
        return opts, (version or 0) + 1

    @app.callback(
        Output("rs-dates", "value"),
        Output("rs-dates", "minDate"),
        Output("rs-dates", "maxDate"),
        Input("rs-preset", "value"),
        Input("rs-version", "data"),
    )
    def preset(p, _v):
        lo, hi = data.bounds(data.load())
        if hi is None:
            return [None, None], None, None
        hi_ts = pd.Timestamp(hi)
        if p == "month":
            start = hi_ts.replace(day=1)
        elif p == "q":
            start = (hi_ts - pd.DateOffset(months=2)).replace(day=1)
        elif p == "year":
            start = (hi_ts - pd.DateOffset(months=11)).replace(day=1)
        else:
            start = pd.Timestamp(lo)
        start = max(start, pd.Timestamp(lo))
        return [start.date().isoformat(), hi.isoformat()], lo.isoformat(), hi.isoformat()

    kpi_out = []
    for k in ("rev", "profit", "cogs", "checks", "qty", "ret"):
        kpi_out += [Output(f"rs-kpi-{k}", "children"), Output(f"rs-kpi-{k}-sub", "children")]

    @app.callback(
        *kpi_out,
        Output("rs-subtitle", "children"),
        Output("rs-months", "figure"),
        Output("rs-days", "figure"),
        Output("rs-top", "figure"),
        Output("rs-heat", "figure"),
        Output("rs-grid", "rowData"),
        Output("rs-grid", "columnDefs"),
        Output("rs-grid", "dashGridOptions"),
        Input("rs-company", "value"),
        Input("rs-dates", "value"),
        Input("rs-currency", "value"),
        Input("rs-group", "value"),
        Input("rs-search", "value"),
        Input("rs-version", "data"),
        State("rs-grid", "dashGridOptions"),
    )
    def update(company, dates, cur, level, search, _v, grid_opts):
        df = data.load()
        d1, d2 = (list(dates) + [None, None])[:2] if dates else (None, None)
        x = data.prepare(df, company, d1, d2, cur)
        k = data.kpis(x)
        m = data.by_month(x)
        g = data.grouped(x, level)
        model = g if level == "model" else data.grouped(x, "model")
        kp = [
            _money(k["rev"], cur), f"Продажи {_money(k['sale'], cur)}",
            _money(k["profit"], cur), f"Валовая маржа {_pct(k['margin'])}",
            _money(k["cogs"], cur), "Себестоимость проданного за вычетом возвратов",
            _n(k["checks"]), f"Средний чек {_money(k['avg_check'], cur)} с НДС",
            _n(k["qty"]), f"В чеке в среднем {_n(k['upt'], 1)} шт",
            _money(k["ret"], cur), f"{_pct(k['ret_pct'])} от продаж · скидки {_pct(k['disc_pct'])}",
        ]
        last = data.bounds(df)[1]
        sub = (f"{_period_text(d1, d2)} · без НДС · данные по {last:%d.%m.%Y}" if last
               else "Продажи ещё не загружены")
        total = {"rev": g["rev"].sum(), "sale": g["sale"].sum(), "ret": g["ret"].sum(), "cogs": g["cogs"].sum(),
                 "profit": g["profit"].sum(), "qty": g["qty"].sum(), "qty_ret": g["qty_ret"].sum(),
                 "disc": g["disc"].sum(), "share": 100.0 if len(g) else None,
                 "margin": (g["profit"].sum() / g["rev"].sum() * 100) if g["rev"].sum() else None,
                 "checks": int(x.loc[x["is_sale"], "doc_number"].nunique())}
        first = {"model": "article_invoice", "sku": "article", "check": "doc_number", "day": "d", "month": "month"}
        total[first[level]] = "Итого"
        opts = dict(grid_opts or {})
        opts.update(quickFilterText=search or "", pinnedBottomRowData=[total])
        return (*kp, sub, charts.months(m, cur), charts.days(data.by_day(x), cur), charts.top(model, cur),
                charts.heatmap(data.heat(x), cur), _rows(g), column_defs(level, cur), opts)

    @app.callback(
        Output("rs-download", "data"),
        Input("rs-export", "n_clicks"),
        State("rs-company", "value"),
        State("rs-company", "data"),
        State("rs-dates", "value"),
        State("rs-currency", "value"),
        State("rs-group", "value"),
        prevent_initial_call=True,
    )
    def download(_n_clicks, company, companies, dates, cur, level):
        df = data.load()
        d1, d2 = (list(dates) + [None, None])[:2] if dates else (None, None)
        x = data.prepare(df, company, d1, d2, cur)
        name = next((c["label"] for c in companies or [] if c["value"] == company), "Все компании")
        meta = {"company": name, "period": _period_text(d1, d2), "currency": cur}
        content = export.build(x, data.kpis(x), data.by_month(x), data.grouped(x, level), level, meta)
        fname = f"Розничные продажи {pd.Timestamp(d1 or date.today()):%Y-%m-%d}_{pd.Timestamp(d2 or date.today()):%Y-%m-%d} {cur}.xlsx"
        return dcc.send_bytes(content, fname)
