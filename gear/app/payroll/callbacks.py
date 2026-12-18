# gear/app/payroll/callbacks.py
from __future__ import annotations

import base64
from pathlib import Path

import dash_mantine_components as dmc
import pandas as pd
from dash import Input, Output, State, dcc, html, no_update
from dash_iconify import DashIconify

from ..retail_sales.callbacks import _money, _n, _pct
from ..retail_sales.layout import LABEL, MONEY, NUM_COL, PCT
from . import charts, data, export
from .config import COLORS, MONTHS_RU
from .layout import P, match_cols

UNLINK = "— отвязать —"
MONTHS_FULL = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
               "ноябрь", "декабрь"]


def _mlabel(t) -> str:
    t = pd.Timestamp(t)
    return f"{MONTHS_FULL[t.month - 1]} {t.year}"


def _records(df: pd.DataFrame, money=()) -> list[dict]:
    out = df.copy()
    for c in out.columns:
        if c in money:
            out[c] = out[c].round(0)
    for c in ("period", "first", "last"):
        if c in out.columns:
            out[c + "_label"] = out[c].map(_mlabel)
            out[c] = out[c].dt.strftime("%Y-%m-%d")
    return out.astype(object).where(pd.notna(out), None).to_dict("records")


def _period_text(d1, d2) -> str:
    if not d1:
        return "Весь период"
    a, b = pd.Timestamp(d1), pd.Timestamp(d2 or d1)
    return f"{a:%m.%Y} – {b:%m.%Y}" if (a.year, a.month) != (b.year, b.month) else _mlabel(a)


def column_defs(level: str, cur: str) -> list[dict]:
    m = lambda f, h, **kw: {"field": f, "headerName": f"{h}, {cur}", "valueFormatter": MONEY, **NUM_COL, **kw}
    head = {
        "person": [{"field": "name", "headerName": "Сотрудник", "pinned": "left", "minWidth": 220},
                   {"field": "department", "headerName": "Подразд.", "minWidth": 90},
                   {"field": "position_ru", "headerName": "Должность", "minWidth": 180},
                   {"field": "months", "headerName": "Месяцев", **NUM_COL, "minWidth": 80}],
        "month": [{"field": "period", "headerName": "Месяц", "valueFormatter": LABEL("period"), "pinned": "left",
                   "minWidth": 140, "sort": "asc"},
                  {"field": "people", "headerName": "Сотрудников", **NUM_COL, "minWidth": 100}],
        "dept": [{"field": "department", "headerName": "Подразделение", "pinned": "left", "minWidth": 140},
                 {"field": "people", "headerName": "Сотрудников", **NUM_COL, "minWidth": 100}],
        "position": [{"field": "position_ru", "headerName": "Должность", "pinned": "left", "minWidth": 220},
                     {"field": "people", "headerName": "Сотрудников", **NUM_COL, "minWidth": 100}],
        "rows": [{"field": "period", "headerName": "Месяц", "valueFormatter": LABEL("period"), "pinned": "left",
                  "minWidth": 130},
                 {"field": "name", "headerName": "Сотрудник", "pinned": "left", "minWidth": 200},
                 {"field": "department", "headerName": "Подразд.", "minWidth": 90},
                 {"field": "position_ru", "headerName": "Должность", "minWidth": 170}],
    }[level]
    body = [m("fot", "ФОТ", sort="desc" if level != "month" else None, cellStyle={"fontWeight": 600},
              minWidth=130),
            m("accrued", "Начислено"), m("net", "На руки"), m("income_tax", "Подоходный"),
            m("pension", "Пенсионный"), m("stamp", "Гербовый"), m("insurance", "Страховой"),
            m("employer", "Взносы работодателя"), m("vacation", "Отпускные"), m("sick", "Больничные"),
            m("final", "Окончат. расчёт"), m("avg", "Средняя в месяц")]
    if level == "rows":
        body += [m("paid", "Выплачено"), m("to_pay", "К выплате")]
    if level != "rows":
        body.insert(1, {"field": "share", "headerName": "Доля ФОТ, %", "valueFormatter": PCT, **NUM_COL,
                        "minWidth": 90})
    for c in body:
        if c.get("sort") is None:
            c.pop("sort", None)
    return head + body


MANAGE_PERM = "payroll.change_payrollline"          # загрузка и сопоставление; просмотр — без вкладок


def can_manage(kw: dict) -> bool:
    user = kw.get("user") or getattr(kw.get("request"), "user", None)
    return bool(user and user.is_authenticated and (user.is_superuser or user.has_perm(MANAGE_PERM)))


def register(app):

    @app.callback(
        Output(f"{P}-tab-match", "style"), Output(f"{P}-tab-upload", "style"),
        Output(f"{P}-match-wrap", "style"), Output(f"{P}-upload-wrap", "style"),
        Input(f"{P}-version", "data"),
    )
    def access(_v, **kw):
        show = {} if can_manage(kw) else {"display": "none"}
        return show, show, show, show

    # ---------------------------------------------------------------- компании, период
    @app.callback(
        Output(f"{P}-company", "data"), Output(f"{P}-up-company", "data"), Output(f"{P}-version", "data"),
        Input(f"{P}-refresh", "n_clicks"), Input(f"{P}-bump-up", "data"), Input(f"{P}-bump-match", "data"),
        Input(f"{P}-bump-rematch", "data"), State(f"{P}-version", "data"),
    )
    def refresh(n, _b1, _b2, _b3, v):
        df = data.load(force=bool(n or _b1 or _b2 or _b3))
        from corporate.models import Owners
        allc = [{"value": str(o.id), "label": o.name} for o in Owners.objects.order_by("name")]
        return [{"value": c["value"], "label": c["label"]} for c in data.companies(df)], allc, (v or 0) + 1

    @app.callback(
        Output(f"{P}-dates", "value"), Output(f"{P}-currency", "value"),
        Input(f"{P}-preset", "value"), Input(f"{P}-version", "data"), Input(f"{P}-company", "value"),
        State(f"{P}-currency", "value"),
    )
    def preset(p, _v, company, cur):
        df = data.load()
        if company:
            df = df.loc[df["owner_id"] == int(company)]
            own = df["cur"].iloc[0] if not df.empty else cur
            cur = own if own in ("AMD", "RUB") else "RUB"
        elif df["cur"].nunique() > 1:                 # несколько компаний в разных валютах — в рублях
            cur = "RUB"
        if df.empty:
            return None, cur
        lo, hi = df["period"].min(), df["period"].max()
        start = {"month": hi, "q": hi - pd.DateOffset(months=2), "year": hi - pd.DateOffset(months=11)}.get(p, lo)
        start = max(start, lo)
        return [start.strftime("%Y-%m-%d"), hi.strftime("%Y-%m-%d")], cur

    @app.callback(
        Output(f"{P}-people", "data"), Output(f"{P}-people", "value"),
        Input(f"{P}-company", "value"), Input(f"{P}-version", "data"), State(f"{P}-people", "value"),
    )
    def people_opts(company, _v, picked):
        opts = data.people(data.load(), company)
        keys = {o["value"] for o in opts}
        return opts, [k for k in (picked or []) if k in keys]

    def _slice(company, dates, cur, persons=None):
        df = data.load()
        d1, d2 = (list(dates) + [None, None])[:2] if dates else (None, None)
        return df, d1, d2, data.prepare(df, company, d1, d2, cur or "AMD", persons)

    # ---------------------------------------------------------------- обзор
    kpi_out = []
    for k in ("fot", "net", "taxes", "people", "avg", "leave"):
        kpi_out += [Output(f"{P}-kpi-{k}", "children"), Output(f"{P}-kpi-{k}-sub", "children")]

    @app.callback(
        *kpi_out, Output(f"{P}-subtitle", "children"), Output(f"{P}-alert", "children"),
        Output(f"{P}-tab-match", "children"),
        Output(f"{P}-months", "figure"), Output(f"{P}-avg", "figure"), Output(f"{P}-dept", "figure"),
        Output(f"{P}-struct", "figure"),
        Input(f"{P}-company", "value"), Input(f"{P}-dates", "value"), Input(f"{P}-currency", "value"),
        Input(f"{P}-people", "value"), Input(f"{P}-version", "data"),
    )
    def summary(company, dates, cur, persons, _v, **kw):
        df, d1, d2, x = _slice(company, dates, cur, persons)
        k = data.kpis(x)
        cur = cur or "AMD"
        if not k:
            kp = ["—", " "] * 6
        else:
            share = k["taxes"] / k["fot"] * 100 if k["fot"] else None
            chg = []
            if k["hired"]:
                chg.append(f"+{k['hired']} пришли")
            if k["left"]:
                chg.append(f"−{k['left']} ушли")
            kp = [
                _money(k["fot"], cur), f"Начислено {_money(k['accrued'], cur)} · за {k['months']} мес.",
                _money(k["net"], cur), "Начислено за вычетом налогов и взносов",
                _money(k["taxes"], cur), f"{_pct(share)} ФОТ · подоходный {_money(k['income_tax'], cur)}",
                _n(k["people"]), f"в {_mlabel(k['last'])}" + (f" · {', '.join(chg)}" if chg else ""),
                _money(k["avg"], cur), "Начислено на сотрудника в месяц, в среднем",
                _money(k["leave"], cur), f"Окончательный расчёт {_money(k['final'], cur)}",
            ]
        un = data.unmatched(df, company)
        n_un = un["person_key"].nunique() if not un.empty else 0
        alert = None
        if n_un and can_manage(kw):
            alert = dmc.Alert(
                f"{n_un} сотрудник(ов) не сопоставлены с контрагентами — их зарплата всё равно попадает в P&L, "
                "но без привязки к контрагенту и договору. Откройте вкладку «Сопоставление».",
                title="Есть несопоставленные сотрудники", color="yellow", variant="light", mt=14,
                icon=DashIconify(icon="solar:danger-triangle-linear", width=20))
        tab = ["Сопоставление", dmc.Badge(str(n_un), color="yellow", size="sm", ml=6, variant="filled")] \
            if n_un else "Сопоставление"
        if df.empty:
            sub = "Ведомости ещё не загружены — вкладка «Загрузка ведомостей»"
        elif x.empty:
            sub = f"{_period_text(d1, d2)} · нет ведомостей за этот период"
        else:
            sub = f"{_period_text(d1, d2)} · суммы в {cur} · по начислению (расчётные ведомости)"
            if persons:
                sub += f" · выбрано сотрудников: {len(persons)}"
        m = data.by_month(x)
        return (*kp, sub, alert, tab, charts.months(m, cur), charts.avg_salary(m, cur), charts.departments(x, cur),
                charts.structure(x, cur))

    @app.callback(
        Output(f"{P}-grid", "rowData"), Output(f"{P}-grid", "columnDefs"), Output(f"{P}-grid", "dashGridOptions"),
        Input(f"{P}-company", "value"), Input(f"{P}-dates", "value"), Input(f"{P}-currency", "value"),
        Input(f"{P}-group", "value"), Input(f"{P}-people", "value"), Input(f"{P}-version", "data"),
        State(f"{P}-grid", "dashGridOptions"),
    )
    def grid(company, dates, cur, level, persons, _v, opts):
        _df, _d1, _d2, x = _slice(company, dates, cur, persons)
        g = data.grouped(x, level)
        money = ["fot", "accrued", "net", "taxes", "income_tax", "pension", "stamp", "insurance", "employer",
                 "vacation", "sick", "final", "avg", "paid", "to_pay", "base", "hourly", "other"]
        opts = dict(opts or {})
        if g.empty:
            opts["pinnedBottomRowData"] = []
            return [], column_defs(level, cur or "AMD"), opts
        total = {c: round(float(g[c].sum())) for c in money if c in g and c != "avg"}
        first = {"person": "name", "month": "period", "dept": "department", "position": "position_ru",
                 "rows": "name"}[level]
        total[first] = f"Итого · {len(g)}"
        total["share"] = 100.0 if level != "rows" else None
        opts["pinnedBottomRowData"] = [total]
        return _records(g, money), column_defs(level, cur or "AMD"), opts

    app.clientside_callback(
        """function(v){ if (window.dash_ag_grid && dash_ag_grid.getApi) { try {
            dash_ag_grid.getApi('%s-grid').setGridOption('quickFilterText', v || ''); } catch(e){} }
            return window.dash_clientside.no_update; }""" % P,
        Output(f"{P}-search-sink", "data"), Input(f"{P}-search", "value"),
    )

    @app.callback(
        Output(f"{P}-download", "data"), Input(f"{P}-export", "n_clicks"),
        State(f"{P}-company", "value"), State(f"{P}-company", "data"), State(f"{P}-dates", "value"),
        State(f"{P}-currency", "value"), State(f"{P}-people", "value"), State(f"{P}-people", "data"),
        prevent_initial_call=True,
    )
    def download(_n, company, companies, dates, cur, persons, people_opts):
        _df, d1, d2, x = _slice(company, dates, cur, persons)
        name = next((c["label"] for c in companies or [] if c["value"] == company), "Все компании")
        sub = f"{name} · {_period_text(d1, d2)}"
        if persons:
            labels = {o["value"]: o["label"] for o in people_opts or []}
            names = [labels.get(k, k) for k in persons]
            sub += " · " + (", ".join(names) if len(names) <= 3 else f"сотрудников: {len(names)}")
        content = export.build(data.by_month(x), data.grouped(x, "person"), data.grouped(x, "rows"), sub,
                               cur or "AMD")
        return dcc.send_bytes(content, f"Зарплата {name} {_period_text(d1, d2)} {cur}.xlsx".replace("/", "-"))

    # ---------------------------------------------------------------- загрузка
    @app.callback(
        Output(f"{P}-up-result", "children"), Output(f"{P}-bump-up", "data"),
        Input(f"{P}-upload", "contents"), State(f"{P}-upload", "filename"), State(f"{P}-up-company", "value"),
        State(f"{P}-bump-up", "data"), prevent_initial_call=True,
    )
    def upload(contents, names, owner_id, n, **kw):
        if not contents:
            return no_update, no_update
        if not can_manage(kw):
            return dmc.Alert("Нет прав на загрузку ведомостей.", color="red", variant="light"), no_update
        if not owner_id:
            return dmc.Alert("Сначала выберите компанию.", color="red", variant="light"), no_update
        from django.conf import settings
        from corporate.models import Owners
        from payroll.loader import load_file
        owner = Owners.objects.get(pk=int(owner_id))
        folder = Path(settings.MEDIA_ROOT) / "payroll_inbox" / str(owner.pk)
        folder.mkdir(parents=True, exist_ok=True)
        targets = []
        for content, fname in sorted(zip(contents, names), key=lambda t: t[1]):
            raw = base64.b64decode(content.split(",", 1)[1])
            import hashlib
            target = folder / f"{hashlib.sha1(raw).hexdigest()[:10]}_{Path(fname).name}"   # у ЗУП имена одинаковые
            target.write_bytes(raw)
            targets.append(target)
        from payroll.loader import load_files
        log = []
        out = []
        try:
            res = load_files(targets, owner, log=log.append)
            warn = any(r["new"] or r["warnings"] for r in res)
            out.append(dmc.Alert(html.Div([html.Div(line) for line in log]),
                                 title=f"Загружено месяцев: {len(res)}", color="yellow" if warn else "teal",
                                 variant="light", mb=8))
        except Exception as e:
            if log:
                out.append(dmc.Alert(html.Div([html.Div(line) for line in log]), title="Загружено до ошибки",
                                     color="yellow", variant="light", mb=8))
            out.append(dmc.Alert(f"{type(e).__name__}: {e}", title="Ошибка", color="red", variant="light", mb=8))
        return out, (n or 0) + 1

    @app.callback(Output(f"{P}-loaded", "rowData"), Input(f"{P}-version", "data"))
    def loaded(_v):
        df = data.load()
        if df.empty:
            return []
        g = (df.groupby(["company", "period"])
             .agg(people=("who", "nunique"), accrued=("accrued", "sum"), income_tax=("income_tax", "sum"),
                  unmatched=("matched", lambda s: int((~s).sum())), source_file=("source_file", "last"))
             .reset_index().sort_values(["period", "company"], ascending=[False, True]))
        return _records(g, ["accrued", "income_tax"])

    # ---------------------------------------------------------------- сопоставление
    @app.callback(
        Output(f"{P}-match", "rowData"), Output(f"{P}-options", "data"), Output(f"{P}-match", "columnDefs"),
        Input(f"{P}-version", "data"), Input(f"{P}-company", "value"), Input(f"{P}-match-mode", "value"),
    )
    def match_rows(_v, company, mode):
        cols = match_cols(data.positions())
        un = data.unmatched(data.load(), company, everyone=(mode == "all"))
        if un.empty:
            return [], {}, cols
        opts = data.labor_counterparties(un["owner_id"].unique())
        lookup = {}
        rows = _records(un, ["accrued"])
        for r in rows:
            r["rid"] = f"{r['owner_id']}|{r['person_key']}"
            choices = list(opts.get(r["owner_id"], []))
            cur = None
            if r.get("cp_id") is not None and pd.notna(r["cp_id"]):
                cur = next((lbl for cp, _ct, lbl in choices if cp == int(r["cp_id"])), None)
                if cur is None:                          # привязан к контрагенту без трудового договора
                    cur = f"{r.get('cp') or ''} · без трудового договора"
                    choices.append((int(r["cp_id"]), None, cur))
            r["size_options"] = [""] + [lbl for _cp, _ct, lbl in choices] + ([UNLINK] if cur else [])
            r["choice"] = cur or ""
            r["status"] = "✓" if cur else "не сопоставлен"
            r["pos"] = r["pos0"] = r.get("pos_contract") or ""
            r["cp_label0"] = r["choice"]
            for cp, ct, lbl in choices:
                lookup[f"{r['owner_id']}|{lbl}"] = [cp, ct]
            lookup[f"{r['owner_id']}|{UNLINK}"] = [None, None]
        return rows, lookup, cols

    # в django-plotly-dash глобальный dash.ctx недоступен — каждая кнопка отдельным колбэком
    @app.callback(
        Output(f"{P}-picks", "data"),
        Input(f"{P}-match", "cellValueChanged"), State(f"{P}-picks", "data"),
        prevent_initial_call=True,
    )
    def picks(changed, cur):
        cur = dict(cur or {})
        for ch in (changed if isinstance(changed, list) else [changed] if changed else []):
            d = (ch or {}).get("data") or {}
            if d.get("rid"):
                cur[d["rid"]] = {"choice": d.get("choice") or "", "choice0": d.get("cp_label0"),
                                 "pos": d.get("pos") or "", "pos0": d.get("pos0") or ""}
        return cur

    @app.callback(
        Output(f"{P}-match-msg", "children"), Output(f"{P}-bump-match", "data"),
        Input(f"{P}-save", "n_clicks"),
        State(f"{P}-picks", "data"), State(f"{P}-options", "data"), State(f"{P}-bump-match", "data"),
        prevent_initial_call=True,
    )
    def save(_s, picks, lookup, n, **kw):
        from contracts.models import Contracts
        from payroll.models import PayrollLine, Position
        if not can_manage(kw):
            return dmc.Alert("Нет прав на сопоставление.", color="red", variant="light", mb=10), no_update
        done = pos_done = 0
        no_contract = []
        for rid, v in (picks or {}).items():
            owner_id, key = rid.split("|", 1)
            v = v if isinstance(v, dict) else {"choice": v}
            lines = PayrollLine.objects.filter(owner_id=int(owner_id), person_key=key)
            pick = (lookup or {}).get(f"{owner_id}|{v.get('choice') or ''}")
            if pick and v.get("choice") != v.get("choice0"):
                done += lines.update(counterparty_id=pick[0], contract_id=pick[1]) and 1
            if "pos" in v and (v.get("pos") or "") != (v.get("pos0") or ""):
                ct = (lines.exclude(contract_id=None).order_by("-period").values_list("contract_id", flat=True)
                      .first())
                if not ct:
                    no_contract.append(lines.values_list("name_ru", flat=True).first() or key[:6])
                    continue
                pos = Position.objects.filter(name=v["pos"]).first() if v.get("pos") else None
                Contracts.objects.filter(pk=ct).update(position=pos)
                pos_done += 1
        if not done and not pos_done and not no_contract:
            return dmc.Alert("Ничего не изменено: кликните в жёлтую ячейку «Контрагент» или «Должность», выберите "
                             "из списка и нажмите «Сохранить».", color="gray", variant="light", mb=10), no_update
        parts = []
        if done:
            parts.append(f"контрагент: {done} сотрудник(ов), привязка применена ко всем их месяцам")
        if pos_done:
            parts.append(f"должность записана в трудовой договор: {pos_done}")
        if no_contract:
            parts.append("без трудового договора, должность не сохранена: " + ", ".join(no_contract)
                         + " — сначала сопоставьте с контрагентом")
        return (dmc.Alert("Сохранено — " + "; ".join(parts) + ".", color="yellow" if no_contract else "teal",
                          variant="light", mb=10), (n or 0) + 1)

    @app.callback(
        Output(f"{P}-nopos-dl", "data"), Input(f"{P}-nopos", "n_clicks"), State(f"{P}-company", "value"),
        prevent_initial_call=True,
    )
    def nopos_download(_n, company, **kw):
        if not can_manage(kw):
            return no_update
        g = data.no_position(data.load(), company)
        return dcc.send_bytes(export.build_nopos(_records(g)), "Сотрудники без должности.xlsx")

    @app.callback(
        Output(f"{P}-rematch-msg", "children"), Output(f"{P}-bump-rematch", "data"),
        Input(f"{P}-rematch", "n_clicks"), State(f"{P}-bump-rematch", "data"),
        prevent_initial_call=True,
    )
    def rematch_btn(_r, n, **kw):
        from payroll.loader import rematch
        if not can_manage(kw):
            return dmc.Alert("Нет прав на сопоставление.", color="red", variant="light", mb=10), no_update
        k = rematch()
        return dmc.Alert(f"Найдено автоматически: {k} строк.", color="teal" if k else "gray", variant="light",
                         mb=10), (n or 0) + 1
