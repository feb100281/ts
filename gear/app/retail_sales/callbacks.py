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


MONEY_COLS = ("rev", "rev_vat", "vat", "sale", "ret", "cogs", "profit", "disc", "qty", "qty_ret")
MONTHS_FULL = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь",
               "октябрь", "ноябрь", "декабрь"]


def _rows(df: pd.DataFrame) -> list[dict]:
    out = df.copy()
    num = out.select_dtypes("number").columns
    out[num] = out[num].round(1)
    money = [m for m in MONEY_COLS if m in out]
    out[money] = out[money].round(0)
    if "week" in out and "week_label" not in out:
        out["week_label"] = data.week_label(out["week"])[0]
    if "month" in out:
        out["month_label"] = [f"{MONTHS_FULL[t.month - 1]} {t.year}" for t in out["month"]]
    for c in ("d", "last"):
        if c in out:
            out[f"{c}_label"] = out[c].dt.strftime("%d.%m.%Y")
    for c in ("d", "last", "month", "week"):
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

    def _slice(company, dates, cur, lang=None):
        df = data.load()
        d1, d2 = (list(dates) + [None, None])[:2] if dates else (None, None)
        return df, d1, d2, data.with_lang(data.prepare(df, company, d1, d2, cur), lang)

    @app.callback(
        *kpi_out,
        Output("rs-subtitle", "children"),
        Output("rs-months", "figure"),
        Output("rs-top", "figure"),
        Output("rs-heat", "figure"),
        Input("rs-company", "value"),
        Input("rs-dates", "value"),
        Input("rs-currency", "value"),
        Input("rs-version", "data"),
        Input("rs-lang", "value"),
    )
    def summary(company, dates, cur, _v, lang):
        df, d1, d2, x = _slice(company, dates, cur, lang)
        k = data.kpis(x)
        kp = [
            _money(k["rev"], cur), f"С НДС {_money(k['rev_vat'], cur)} · НДС {_money(k['vat'], cur)}",
            _money(k["profit"], cur), f"Валовая маржа {_pct(k['margin'])}",
            _money(k["cogs"], cur), "Себестоимость проданного за вычетом возвратов",
            _n(k["checks"]), f"Средний чек {_money(k['avg_check'], cur)} с НДС",
            _n(k["qty"]), f"В чеке в среднем {_n(k['upt'], 1)} шт",
            _money(k["ret"], cur), f"{_pct(k['ret_pct'])} от продаж {_money(k['sale'], cur)} · скидки {_pct(k['disc_pct'])}",
        ]
        lo, hi = data.bounds(df)
        if hi is None:
            sub = "Продажи ещё не загружены — загрузите файл 1С в админке «Розничные продажи»"
        elif x.empty:
            sub = (f"{_period_text(d1, d2)} · нет данных за этот период: продажи загружены "
                   f"с {lo:%d.%m.%Y} по {hi:%d.%m.%Y}")
        else:
            sub = f"{_period_text(d1, d2)} · суммы без НДС, если не указано иное · загружено по {hi:%d.%m.%Y}"
        model = data.grouped(x, "model")
        return (*kp, sub, charts.months(data.by_month(x), cur), charts.top(model, cur),
                charts.heatmap(data.heat(x), cur))

    @app.callback(
        Output("rs-days", "figure"),
        Output("rs-days-sub", "children"),
        Input("rs-company", "value"),
        Input("rs-dates", "value"),
        Input("rs-currency", "value"),
        Input("rs-gran", "value"),
        Input("rs-version", "data"),
    )
    def dynamics(company, dates, cur, gran, _v):
        _df, _d1, _d2, x = _slice(company, dates, cur)
        if gran == "week":
            return (charts.weeks(data.by_week(x), cur),
                    "Выручка по неделям (пн–вс), над столбцом — прирост к прошлой неделе; "
                    "светлые — неполные недели")
        return charts.days(data.by_day(x), cur), "Выручка за день и скользящее среднее за 7 дней"

    @app.callback(
        Output("rs-grid", "rowData"),
        Output("rs-grid", "columnDefs"),
        Output("rs-grid", "dashGridOptions"),
        Input("rs-company", "value"),
        Input("rs-dates", "value"),
        Input("rs-currency", "value"),
        Input("rs-group", "value"),
        Input("rs-version", "data"),
        Input("rs-lang", "value"),
        State("rs-grid", "dashGridOptions"),
    )
    def grid(company, dates, cur, level, _v, lang, grid_opts):
        _df, _d1, _d2, x = _slice(company, dates, cur, lang)
        g = data.grouped(x, level)
        total = {"rev": g["rev"].sum(), "rev_vat": g["rev_vat"].sum(), "vat": g["vat"].sum(), "sale": g["sale"].sum(), "ret": g["ret"].sum(), "cogs": g["cogs"].sum(),
                 "profit": g["profit"].sum(), "qty": g["qty"].sum(), "qty_ret": g["qty_ret"].sum(),
                 "disc": g["disc"].sum(), "share": 100.0 if len(g) else None,
                 "margin": (g["profit"].sum() / g["rev"].sum() * 100) if g["rev"].sum() else None,
                 "checks": int(x.loc[x["is_sale"], "doc_number"].nunique())}
        first = {"model": "article_invoice", "sku": "article", "check": "doc_number", "day": "d", "week": "week",
                 "month": "month"}
        total[first[level]] = f"Итого · {len(g):,} строк".replace(",", " ")
        opts = dict(grid_opts or {})
        opts["pinnedBottomRowData"] = [{k: ((round(float(v)) if k in MONEY_COLS else round(float(v), 1))
                                            if isinstance(v, (int, float)) and k != "checks" else v)
                                        for k, v in total.items()}]
        return _rows(g), column_defs(level, cur), opts

    # поиск — прямо в браузере, без запроса к серверу
    app.clientside_callback(
        """
        function(value) {
            if (window.dash_ag_grid && dash_ag_grid.getApi) {
                try { dash_ag_grid.getApi('rs-grid').setGridOption('quickFilterText', value || ''); } catch (e) {}
            }
            return window.dash_clientside.no_update;
        }
        """,
        Output("rs-search-sink", "data"),
        Input("rs-search", "value"),
    )

    @app.callback(
        Output("rs-download", "data"),
        Input("rs-export", "n_clicks"),
        State("rs-company", "value"),
        State("rs-company", "data"),
        State("rs-dates", "value"),
        State("rs-currency", "value"),
        State("rs-group", "value"),
        State("rs-lang", "value"),
        prevent_initial_call=True,
    )
    def download(_n_clicks, company, companies, dates, cur, level, lang):
        df = data.load()
        d1, d2 = (list(dates) + [None, None])[:2] if dates else (None, None)
        x = data.with_lang(data.prepare(df, company, d1, d2, cur), lang)
        name = next((c["label"] for c in companies or [] if c["value"] == company), "Все компании")
        meta = {"company": name, "period": _period_text(d1, d2), "currency": cur}
        content = export.build(x, data.kpis(x), data.by_month(x), data.grouped(x, level), level, meta,
                               weeks=data.by_week(x))
        fname = f"Розничные продажи {pd.Timestamp(d1 or date.today()):%Y-%m-%d}_{pd.Timestamp(d2 or date.today()):%Y-%m-%d} {cur}.xlsx"
        return dcc.send_bytes(content, fname)

    # ---------------------------------------------------------------- загрузка файла продаж
    def can_upload(kw: dict) -> bool:
        user = kw.get("user") or getattr(kw.get("request"), "user", None)
        return bool(user and user.is_authenticated and (user.is_superuser or user.has_perm("sales.change_retailsale")))

    @app.callback(Output("rs-up-open", "style"), Input("rs-version", "data"))
    def up_access(_v, **kw):
        return {} if can_upload(kw) else {"display": "none"}

    @app.callback(
        Output("rs-up-modal", "opened"), Output("rs-up-tick", "disabled"),
        Input("rs-up-open", "n_clicks"), prevent_initial_call=True,
    )
    def up_open(_n):
        return True, False

    @app.callback(
        Output("rs-up-msg", "children"),
        Input("rs-upload", "contents"), State("rs-upload", "filename"), State("rs-up-force", "checked"),
        prevent_initial_call=True,
    )
    def up_file(contents, name, force, **kw):
        import base64
        import dash_mantine_components as dmc
        from sales.retail_upload import start
        if not contents:
            return no_update
        if not can_upload(kw):
            return dmc.Alert("Нет прав на загрузку продаж.", color="red", variant="light", radius=0)
        ok, msg = start(name, base64.b64decode(contents.split(",", 1)[1]), force=bool(force), who="дашборд")
        return dmc.Alert(msg + (". Ход — в журнале ниже." if ok else ""), color="teal" if ok else "red",
                         variant="light", radius=0)

    @app.callback(
        Output("rs-up-log", "children"), Output("rs-up-status", "children"), Output("rs-up-status", "color"),
        Output("rs-up-months", "rowData"),
        Input("rs-up-tick", "n_intervals"), Input("rs-up-modal", "opened"),
    )
    def up_tick(_n, opened):
        if not opened:
            return no_update, no_update, no_update, no_update
        from sales.retail_upload import busy, log_tail, months
        rows = months()
        for r in rows:
            r["period_label"] = f"{r['period']:%m.%Y}"
            r["period"] = r["period"].isoformat()
            for k in ("sales", "returns", "cost", "cost_ret"):
                r[k] = float(r[k] or 0)
        b = busy()
        return log_tail(6000), ("идёт загрузка…" if b else "готово"), ("yellow" if b else "teal"), rows
