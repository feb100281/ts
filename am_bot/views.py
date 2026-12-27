# am_bot/views.py
"""Содержимое разделов: текст, картинка, Excel. Данные продаж — витрины am_dwh, финансы — ts."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable

import pandas as pd

from gear.app.am_ops import data as ops
from gear.app.am_ops.config import DIM_LABEL, PAY_COLORS, PAY_LABELS

from . import charts, fin, fmt, periods, xl
from .fmt import esc

_prep: dict = {}
_lock = threading.Lock()


@dataclass
class Reply:
    text: str
    png: bytes | None = None
    xlsx: Callable[[], tuple[str, bytes]] | None = None
    extra: list = field(default_factory=list)          # дополнительные сообщения (текст)


# ── данные продаж ──────────────────────────────────────────────────────────

def frames(cur: str = "AMD"):
    with _lock:
        return _frames(cur)


def _frames(cur: str):
    c = ops.load()
    key = (c["sig"], id(c["sales"]))
    if _prep.get("key") != key:
        _prep.clear()
        _prep["key"] = key
    if cur not in _prep:
        _prep[cur] = (ops.prepare(c["sales"], None, {}, None, None, cur), ops.prepare_stock(c["stock"], None, {}, cur),
                      ops.prepare_pay(c["pay"], None, None, None, cur))
    x, st, pay = _prep[cur]
    return c, x, st, pay


def last_day(cur: str = "AMD") -> date | None:
    _, x, _, _ = frames(cur)
    return None if x.empty else x["d"].max().date()


def _cut(x, a, b):
    return x[(x["d"] >= pd.Timestamp(a)) & (x["d"] <= pd.Timestamp(b))]


def _sync_line(c) -> str:
    info = c.get("sync") or {}
    last = info.get("last") or {}
    to = last.get("data_to")
    return f"данные 1С по {fmt.dday(to)}" if to else ""


S = {"AMD": "֏", "RUB": "₽"}
U = {"AMD": "драм", "RUB": "руб."}          # в картинках: в шрифте нет знака драма


# ── утренняя сводка ────────────────────────────────────────────────────────

def morning(cur: str = "AMD", with_finance: bool = True) -> Reply:
    c, x, st, pay = frames(cur)
    if x.empty:
        return Reply("Пока нет данных продаж: витрины Армении не загружены.")
    s = ops.summary(x)
    last = s["last"]
    dk, dp, avg4 = s["day"], s["day_prev"], s["day_avg4"]
    mk, mp_ = s["month"], s["month_prev"]
    m_a, m_b = s["month_range"]
    pm_a, pm_b = s["month_prev_range"]
    import calendar
    dim = calendar.monthrange(last.year, last.month)[1]
    forecast = mk["rev"] / last.day * dim if last.day else None
    pm_full = _cut(x, pm_a, (pm_a + pd.offsets.MonthEnd(0))).rev.sum()
    try:
        fx = fin.amd_fx()
    except Exception:
        fx = None
    rub = (lambda v: f" ≈ {fmt.mln(v * fx['rate'] / 100, 'RUB')}") if fx and cur == "AMD" else (lambda v: "")
    L = []
    L.append(f"☀️ <b>Армения · продажи за {fmt.period(last.date(), last.date())}</b>")
    L.append("")
    L.append(f"<b>Выручка {fmt.mln(dk['rev'], cur)}</b>{rub(dk['rev'])} без НДС")
    cmp_ = []
    if dp.get("rev"):
        cmp_.append(f"{fmt.delta(fmt.ch(dk['rev'], dp['rev']))} к {fmt.WD[last.weekday()]} прошлой недели")
    if avg4:
        cmp_.append(f"{fmt.delta(fmt.ch(dk['rev'], avg4))} к среднему за 4 таких дня")
    if cmp_:
        L.append(" · ".join(cmp_))
    L.append(f"Чеков {fmt.num(dk['checks'])} · средний чек {fmt.money(dk['avg_check'], cur)} · "
             f"{fmt.num(dk['upt'], 1)} шт. в чеке")
    L.append(f"Маржа {fmt.pct(dk['margin'])} · скидка {fmt.pct(dk['disc_pct'])} · возвраты {fmt.pct(dk['ret_pct'])}")
    if dk["brands"]:
        L.append("Лидеры: " + ", ".join(f"{esc(b)} {p:.0f}%" for b, p in dk["brands"]))
    L.append("")
    L.append(f"📅 <b>{fmt.MONTHS[last.month - 1].capitalize()}, 1–{last.day}: {fmt.mln(mk['rev'], cur)}</b>{rub(mk['rev'])} "
             f"{fmt.delta(fmt.ch(mk['rev'], mp_['rev']))} к 1–{pm_b.day} {fmt.MONTHS_GEN[pm_b.month - 1]}")
    if forecast:
        L.append(f"Прогноз на месяц ≈ {fmt.mln(forecast, cur)}"
                 + (f" ({fmt.delta(fmt.ch(forecast, pm_full))} к прошлому месяцу)" if pm_full else ""))
    L.append(f"Маржа {fmt.pct(mk['margin'])} ({fmt.pp((mk['margin'] or 0) - (mp_['margin'] or 0)) if mp_['margin'] else ''}) · "
             f"чеков {fmt.num(mk['checks'])} · средний чек {fmt.money(mk['avg_check'], cur)}")
    wk_a, wk_b = s["week_range"]
    wk, wkp = s["week"], s["week_prev"]
    if wk["rev"]:
        L.append(f"Неделя {wk_a:%d.%m}–{wk_b:%d.%m}: {fmt.mln(wk['rev'], cur)} {fmt.delta(fmt.ch(wk['rev'], wkp['rev']))}")

    # оплаты за день
    p = _cut(pay, last, last)
    if not p.empty and p["amt"].sum():
        g = p.groupby("method")["amt"].sum().sort_values(ascending=False)
        tot = g.sum()
        L.append("")
        L.append("💳 Оплаты: " + " · ".join(f"{PAY_LABELS.get(k, k)} {v / tot * 100:.0f}%" for k, v in g.items() if v))

    # продавцы за день
    sl = ops.sellers(_cut(x, last, last))
    if not sl.empty:
        L.append("👤 Продавцы: " + ", ".join(f"{esc(r.seller)} {fmt.mln(r.rev, cur)}" for r in sl.head(3).itertuples()))

    # товар
    sk = ops.stock_kpis(st) if not st.empty else None
    low = _low_list(st, 3)
    if sk:
        L.append("")
        L.append(f"📦 Остаток {fmt.num(sk['qty'])} шт. на {fmt.mln(sk['cost'], cur)} по себестоимости"
                 + (f" · хватит ≈ на {fmt.num(sk['cover'])} дн." if sk["cover"] else ""))
        if low:
            L.append("Заканчивается из ходового: " + "; ".join(low))

    bal = None
    if with_finance:
        try:
            bal = fin.balances()
        except Exception:
            bal = None
        if bal and bal["rows"]:
            L.append("")
            cash = sum(r["amd"] or 0 for r in bal["rows"] if r["cash"])
            L.append(f"🏦 Деньги на {fmt.dday(bal['last'])}: <b>{fmt.mln(bal['total_amd'], 'AMD')}</b>"
                     f" (≈ {fmt.mln(bal['total_rub'], 'RUB')})" + (f", в кассе {fmt.mln(cash, 'AMD')}" if cash else ""))
    if fx:
        if not (with_finance and bal and bal["rows"]):
            L.append("")
        L.append(f"💱 Курс ЦБ на {fmt.dday(fx['date'])}: 100 ֏ = {fmt.num(fx['rate'], 2)} ₽ "
                 f"({fmt.delta(fx['d1'], 1)} за день, {fmt.delta(fx['d30'], 1)} за месяц"
                 + (f", {fmt.delta(fx['ytd'], 1)} с начала года" if fx.get("ytd") is not None else "") + ")")

    concl = conclusions(s, forecast, pm_full, st, low, fx, x, cur, c)
    if concl:
        L.append("")
        L.append("💡 <b>Выводы</b>")
        L += [f"• {t}" for t in concl]
    sl_ = _sync_line(c)
    if sl_:
        L.append("")
        L.append(f"<i>{sl_}</i>")

    png = morning_chart(x, last, cur)

    def excel():
        return f"Армения_сводка_{last:%Y-%m-%d}.xlsx", morning_xlsx(x, st, pay, last, cur, bal)
    return Reply("\n".join(L), png, excel)


def _low_list(st, n=3) -> list[str]:
    if st.empty:
        return []
    a = ops.stock_by_article(st)
    a = a[(a["status"].isin(["low", "out"])) & (a["sold_28"] >= 3)].sort_values("sold_28", ascending=False)
    out = []
    for r in a.head(n).itertuples():
        left = f"{fmt.num(r.on_hand)} шт." if r.on_hand > 0 else "нет"
        out.append(f"{esc(r.brand)} {esc(r.article)} ({left}, за 28 дн. продано {fmt.num(r.sold_28)})")
    return out


def conclusions(s, forecast, pm_full, st, low, fx, x, cur, c) -> list[str]:
    """Короткие выводы по правилам: только то, что заметно отличается от обычного."""
    out = []
    last = s["last"]
    dk, avg4 = s["day"], s["day_avg4"]
    d = fmt.ch(dk["rev"], avg4)
    if d is not None and abs(d) >= 15:
        out.append(f"Вчера выручка {'выше' if d > 0 else 'ниже'} обычного для {fmt.WD[last.weekday()]} на "
                   f"{abs(d):.0f}%" + (" — проверьте, не было ли закрытия смены или сбоя выгрузки." if d < -40 else "."))
    if forecast and pm_full:
        f = fmt.ch(forecast, pm_full)
        if abs(f) >= 5:
            out.append(f"Месяц идёт {'лучше' if f > 0 else 'хуже'} прошлого: при текущем темпе выйдет "
                       f"{fmt.mln(forecast, cur)}, это {fmt.delta(f)} к итогу прошлого месяца.")
    mk, mp_ = s["month"], s["month_prev"]
    if mk.get("margin") is not None and mp_.get("margin") is not None:
        dm = mk["margin"] - mp_["margin"]
        if abs(dm) >= 2:
            out.append(f"Маржа месяца {fmt.pp(dm)} к прошлому месяцу"
                       + (f", скидка {fmt.pp(mk['disc_pct'] - mp_['disc_pct'])}" if mk.get("disc_pct") is not None
                          and mp_.get("disc_pct") is not None and abs(mk["disc_pct"] - mp_["disc_pct"]) >= 1 else "")
                       + ".")
    if mk.get("ret_pct") and mk["ret_pct"] >= 8:
        out.append(f"Возвраты в месяце {fmt.pct(mk['ret_pct'])} от продаж — выше обычного.")
    if mk.get("avg_check") and mp_.get("avg_check"):
        a = fmt.ch(mk["avg_check"], mp_["avg_check"])
        ck = fmt.ch(mk["checks"], mp_["checks"])
        if a is not None and ck is not None and abs(a) >= 7 and abs(ck) >= 7 and (a > 0) != (ck > 0):
            out.append(f"Чеков {fmt.delta(ck)}, средний чек {fmt.delta(a)} — "
                       f"{'покупателей больше, покупают дешевле' if ck > 0 else 'покупателей меньше, но берут дороже'}.")
    if low:
        out.append(f"Заканчивается ходовой товар ({len(low)} поз. в списке) — стоит проверить поставки.")
    if not st.empty:
        sk = ops.stock_kpis(st)
        if sk["cost"] and sk["dead_cost"] / sk["cost"] >= 0.2:
            out.append(f"Залежалось (нет продаж 90+ дней) {fmt.pct(sk['dead_cost'] / sk['cost'] * 100, 0)} "
                       f"остатка — {fmt.mln(sk['dead_cost'], cur)}.")
    if fx and fx.get("d30") is not None and abs(fx["d30"]) >= 2:
        out.append(f"Драм за месяц {'подорожал' if fx['d30'] > 0 else 'подешевел'} к рублю на {fmt.num(abs(fx['d30']), 1)}% — "
                   f"выручка в рублях для мен пака {'растёт' if fx['d30'] > 0 else 'снижается'} при тех же продажах в драмах.")
    info = (c.get("sync") or {}).get("last") or {}
    to = info.get("data_to")
    if to and (date.today() - to).days > 1:
        out.append(f"⚠️ Новых данных из 1С нет с {fmt.dday(to)} — проверьте выгрузку в хранилище.")
    return out[:6]


def morning_chart(x, last, cur) -> bytes:
    a = last - pd.Timedelta(days=34)
    g = ops.by_day(_cut(x, a, last))
    return charts.days(g, "Выручка за 5 недель", f"без НДС, {U[cur]} · тёмные — выходные, линия — среднее за 7 дней", U[cur])


def morning_xlsx(x, st, pay, last, cur, bal) -> bytes:
    a = last - pd.Timedelta(days=34)
    dd = _days_table(_cut(x, a, last))
    m0 = last.replace(day=1)
    sheets = [
        dict(name="По дням", title="Армения · продажи по дням", subtitle=f"{a:%d.%m.%Y}–{last:%d.%m.%Y}, {S[cur]} без НДС",
             cols=DAY_COLS, rows=dd),
        _dim_sheet(_cut(x, m0, last), "brand", f"{m0:%d.%m}–{last:%d.%m.%Y}", cur),
        _sellers_sheet(_cut(x, m0, last), f"{m0:%d.%m}–{last:%d.%m.%Y}", cur),
        _stock_sheet(st, "low", cur),
    ]
    if bal and bal["rows"]:
        sheets.append(_bank_sheet(bal))
    return xl.book(sheets)


# ── продажи за период ──────────────────────────────────────────────────────

DAY_COLS = [("d", "Дата", "date"), ("wd", "День", "text"), ("rev", "Выручка без НДС", "money"),
            ("profit", "Валовая прибыль", "money"), ("margin", "Маржа, %", "pct"), ("checks", "Чеков", "qty"),
            ("avg_check", "Средний чек", "unit"), ("qty", "Штук", "qty"), ("disc_pct", "Скидка, %", "pct"),
            ("ret", "Возвраты", "money")]


def _days_table(x) -> pd.DataFrame:
    if x.empty:
        return pd.DataFrame(columns=[c for c, _, _ in DAY_COLS])
    s = x[x["is_sale"]]
    g = x.groupby("d").agg(rev=("rev", "sum"), profit=("profit", "sum"), ret=("ret", "sum"),
                           disc=("disc", "sum"), qty=("q", "sum"))
    c = s.groupby("d").agg(checks=("doc_number", "nunique"), gross=("gross_vat", "sum"), lv=("list_vat", "sum"))
    g = g.join(c).reset_index()
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] != 0)
    g["avg_check"] = (g["gross"] / g["checks"]).where(g["checks"] > 0)
    g["disc_pct"] = (g["disc"] / g["lv"] * 100).where(g["lv"] > 0)
    g["wd"] = g["d"].dt.weekday.map(lambda i: fmt.WD[i])
    return g


def sales(code: str, cur: str = "AMD") -> Reply:
    c, x, _, _ = frames(cur)
    last = last_day(cur)
    if last is None:
        return Reply("Нет данных продаж.")
    a, b = periods.resolve(code, last)
    cur_x = _cut(x, a, b)
    n = (b - a).days + 1
    pa, pb = a - timedelta(days=n), a - timedelta(days=1)
    if code == "pm" or (a.day == 1 and code == "m"):
        pa = periods.add_months(a, -1)
        pb = min(pa + timedelta(days=(b - a).days), a - timedelta(days=1))
    prev = _cut(x, pa, pb)
    k, kp = ops.kpis(cur_x), ops.kpis(prev)
    if cur_x.empty:
        return Reply(f"📊 За {esc(periods.label(code, a, b))} продаж нет.")
    L = [f"📊 <b>Продажи · {esc(periods.label(code, a, b))}</b>", ""]

    def row(name, key, f, rel=True):
        v, p = k.get(key), kp.get(key)
        dlt = fmt.delta(fmt.ch(v, p)) if rel else (fmt.pp(v - p) if v is not None and p is not None else "")
        return f"{name}: <b>{f(v)}</b>" + (f"  {dlt}" if dlt else "")
    m = lambda v: fmt.money(v, cur)  # noqa: E731
    L += [row("Выручка без НДС", "rev", m), row("Валовая прибыль", "profit", m),
          row("Маржа", "margin", fmt.pct, rel=False), row("Чеков", "checks", fmt.num),
          row("Средний чек", "avg_check", m), row("Штук в чеке", "upt", lambda v: fmt.num(v, 2)),
          row("Скидка", "disc_pct", fmt.pct, rel=False), row("Возвраты", "ret_pct", fmt.pct, rel=False)]
    if n > 1:
        days_n = cur_x["d"].nunique()
        L.append(f"В среднем за день: {m(k['rev'] / days_n if days_n else None)}")
    L.append("")
    L.append(f"<i>Сравнение с {pa:%d.%m}–{pb:%d.%m.%Y}</i>")
    if k.get("cost_known") is not None and k["cost_known"] < 97:
        L.append(f"<i>Себестоимость известна для {k['cost_known']:.0f}% строк — маржа может быть завышена.</i>")
    png = _period_chart(cur_x, a, b, cur, "Выручка")

    def excel():
        dd = _days_table(cur_x)
        st_ = cur_x.groupby("store").agg(rev=("rev", "sum"), profit=("profit", "sum")).reset_index()
        st_["margin"] = (st_["profit"] / st_["rev"] * 100).where(st_["rev"] != 0)
        sheets = [dict(name="По дням", title="Армения · продажи по дням",
                       subtitle=f"{a:%d.%m.%Y}–{b:%d.%m.%Y}, {S[cur]} без НДС", cols=DAY_COLS, rows=dd),
                  dict(name="По магазинам", title="Продажи по магазинам", subtitle=f"{a:%d.%m.%Y}–{b:%d.%m.%Y}",
                       cols=[("store", "Магазин", "text"), ("rev", "Выручка без НДС", "money"),
                             ("profit", "Валовая прибыль", "money"), ("margin", "Маржа, %", "pct")], rows=st_)]
        if n > 62:
            mm = ops.by_month(cur_x)
            mm["label"] = mm["month"].map(lambda d: f"{fmt.MONTHS[d.month - 1]} {d.year}")
            sheets.insert(0, dict(name="По месяцам", title="Продажи по месяцам", subtitle=f"{S[cur]} без НДС",
                                  cols=[("label", "Месяц", "text"), ("rev", "Выручка", "money"),
                                        ("profit", "Прибыль", "money"), ("margin", "Маржа, %", "pct"),
                                        ("checks", "Чеков", "qty"), ("avg_check", "Средний чек", "unit"),
                                        ("disc_pct", "Скидка, %", "pct"), ("ret_pct", "Возвраты, %", "pct")],
                                  rows=mm))
        return f"Армения_продажи_{a:%Y-%m-%d}_{b:%Y-%m-%d}.xlsx", xl.book(sheets)
    return Reply("\n".join(L), png, excel)


def _period_chart(x, a, b, cur, title) -> bytes | None:
    n = (b - a).days + 1
    if x.empty:
        return None
    if n == 1:
        h = x.groupby("hour")["rev"].sum()
        return charts.bars([f"{i}:00" for i in h.index], h.values, f"{title} по часам · {fmt.period(a, b)}",
                           f"без НДС, {U[cur]}", highlight_last=False)
    if n <= 62:
        g = ops.by_day(x)
        return charts.days(g, f"{title} по дням · {fmt.period(a, b)}", f"без НДС, {U[cur]}", U[cur])
    mm = ops.by_month(x)
    return charts.bars([f"{fmt.MONTHS[d.month - 1][:3]}\n{d:%y}" for d in mm["month"]], mm["rev"],
                       f"{title} по месяцам", f"без НДС, {U[cur]}")


# ── бренды и категории ─────────────────────────────────────────────────────

DIMS = ["brand", "tg", "collection", "division", "gender", "category"]


def _dim_sheet(x, dim, sub, cur) -> dict:
    g = ops.grouped(x, [dim])
    return dict(name=DIM_LABEL[dim][:31], title=f"Продажи · {DIM_LABEL[dim]}", subtitle=f"{sub}, {S[cur]} без НДС",
                cols=[(dim, DIM_LABEL[dim], "text"), ("rev", "Выручка", "money"), ("share", "Доля, %", "pct"),
                      ("profit", "Прибыль", "money"), ("margin", "Маржа, %", "pct"), ("qty", "Продано, шт.", "qty"),
                      ("qty_ret", "Возвращено, шт.", "qty"), ("avg_price", "Средняя цена", "unit"),
                      ("disc_pct", "Скидка, %", "pct"), ("checks", "Чеков", "qty")], rows=g)


def assort(dim: str, code: str, cur: str = "AMD") -> Reply:
    _, x, st, _ = frames(cur)
    last = last_day(cur)
    if last is None:
        return Reply("Нет данных продаж.")
    a, b = periods.resolve(code, last)
    cx = _cut(x, a, b)
    g = ops.grouped(cx, [dim])
    g = g[g[dim] != ""]
    if g.empty:
        return Reply(f"За {esc(periods.label(code, a, b))} продаж нет.")
    L = [f"🏷 <b>{DIM_LABEL[dim]} · {esc(periods.label(code, a, b))}</b>", ""]
    for i, r in enumerate(g.head(12).itertuples(), 1):
        L.append(f"{i}. <b>{esc(getattr(r, dim))}</b> — {fmt.mln(r.rev, cur)} · {r.share:.0f}% · маржа {fmt.pct(r.margin, 0)}")
    rest = g.iloc[12:]
    if len(rest):
        L.append(f"…ещё {len(rest)}: {fmt.mln(rest['rev'].sum(), cur)}")
    top = g.head(12)
    png = charts.hbars(top[dim], top["rev"], f"{DIM_LABEL[dim]} · {periods.label(code, a, b)}",
                       f"выручка без НДС, {U[cur]} · доля", shares=list(top["share"]))

    def excel():
        sheets = [_dim_sheet(cx, dim, f"{a:%d.%m.%Y}–{b:%d.%m.%Y}", cur)]
        art = ops.with_stock(ops.grouped(cx, ["article"]), st, ["article"])
        info = cx.groupby("article").agg(brand=("brand", "first"), tg=("tg", "first"))
        art = art.merge(info, left_on="article", right_index=True, how="left")
        art = art[art["rev"] != 0]
        sheets.append(dict(name="Артикулы", title="Продажи по артикулам", subtitle=f"{a:%d.%m.%Y}–{b:%d.%m.%Y}",
                           cols=[("article", "Артикул", "text"), ("name", "Наименование", "text"),
                                 ("brand", "Бренд", "text"), ("tg", "TG", "text"), ("rev", "Выручка", "money"),
                                 ("margin", "Маржа, %", "pct"), ("qty", "Продано, шт.", "qty"),
                                 ("on_hand", "Остаток, шт.", "qty"), ("cover", "Хватит, дн.", "days")], rows=art))
        return f"Армения_{dim}_{a:%Y-%m-%d}_{b:%Y-%m-%d}.xlsx", xl.book(sheets)
    return Reply("\n".join(L), png, excel)


# ── остатки товара ─────────────────────────────────────────────────────────

ST_COLS = [("store", "Магазин", "text"), ("article", "Артикул", "text"), ("name", "Наименование", "text"),
           ("brand", "Бренд", "text"), ("tg", "TG", "text"), ("size", "Размеры", "text"),
           ("on_hand", "Остаток, шт.", "qty"), ("sold_28", "Продано 28 дн.", "qty"), ("sold_90", "Продано 90 дн.", "qty"),
           ("cover", "Хватит, дн.", "days"), ("quiet_days", "Без продаж, дн.", "days"),
           ("cost_unit", "Себест. ед.", "unit"), ("stock_cost", "Остаток по себест.", "money"),
           ("stock_retail", "Остаток в рознице", "money")]
ST_TITLE = {"low": "Заканчивается", "out": "Нет в наличии", "dead": "Залежалось", "all": "Все остатки"}


def _stock_sheet(st, status, cur) -> dict:
    a = ops.stock_by_article(st)
    if status != "all":
        a = a[a["status"] == status]
    a = a.sort_values("sold_28" if status in ("low", "out") else "stock_cost", ascending=False)
    return dict(name=ST_TITLE[status], title=f"Остатки · {ST_TITLE[status]}", subtitle=f"{S[cur]}, по артикулам",
                cols=ST_COLS, rows=a)


def stock(cur: str = "AMD") -> Reply:
    c, _, st, _ = frames(cur)
    if st.empty:
        return Reply("Нет данных об остатках.")
    k = ops.stock_kpis(st)
    a = ops.stock_by_article(st)
    L = ["📦 <b>Остатки товара</b>", "",
         f"На складах и в магазинах: <b>{fmt.num(k['qty'])} шт.</b>, {fmt.num(k['skus'])} позиций",
         f"По себестоимости {fmt.money(k['cost'], cur)} · в рознице {fmt.money(k['retail'], cur)}",
         f"Хватит при текущих продажах ≈ на {fmt.num(k['cover'])} дн." if k["cover"] else "",
         "",
         f"🔻 Заканчивается (меньше чем на 14 дн.): {k['low']} поз.",
         f"⛔ Нет в наличии, но продавалось за 28 дн.: {k['out']} поз.",
         f"💤 Залежалось (нет продаж 90+ дн.): {k['dead']} поз. на {fmt.money(k['dead_cost'], cur)}"]
    if k["no_cost"]:
        L.append(f"<i>Без себестоимости в 1С: {k['no_cost']} строк остатка.</i>")
    hot = a[a["status"].isin(["low", "out"])].sort_values("sold_28", ascending=False).head(8)
    if len(hot):
        L += ["", "<b>Ходовое, что заканчивается</b>"]
        for r in hot.itertuples():
            L.append(f"• {esc(r.brand)} {esc(r.article)} {esc(r.name[:30])} — {fmt.num(r.on_hand)} шт., "
                     f"за 28 дн. {fmt.num(r.sold_28)} шт. ({esc(r.store)})")
    dead = a[a["status"] == "dead"].sort_values("stock_cost", ascending=False).head(5)
    if len(dead):
        L += ["", "<b>Залежалось дороже всего</b>"]
        for r in dead.itertuples():
            L.append(f"• {esc(r.brand)} {esc(r.article)} — {fmt.num(r.on_hand)} шт. на {fmt.mln(r.stock_cost, cur)}, "
                     f"без продаж {fmt.num(r.quiet_days)} дн.")
    by_b = st.groupby("brand")["stock_cost"].sum().sort_values(ascending=False)
    by_b = by_b[by_b.index != ""].head(10)
    png = charts.hbars(by_b.index, by_b.values, "Остаток по брендам", f"по себестоимости, {U[cur]}",
                       shares=list(by_b.values / k["cost"] * 100) if k["cost"] else None) if len(by_b) else None

    def excel():
        return ("Армения_остатки.xlsx",
                xl.book([_stock_sheet(st, s, cur) for s in ("low", "out", "dead", "all")]))
    return Reply("\n".join(t for t in L if t is not None), png, excel)


# ── продавцы ───────────────────────────────────────────────────────────────

def _sellers_sheet(x, sub, cur) -> dict:
    g = ops.sellers(x)
    return dict(name="Продавцы", title="Продавцы", subtitle=f"{sub}, {S[cur]}",
                cols=[("seller", "Продавец", "text"), ("rev", "Выручка без НДС", "money"), ("share", "Доля, %", "pct"),
                      ("checks", "Чеков", "qty"), ("avg_check", "Средний чек", "unit"), ("upt", "Штук в чеке", "rate"),
                      ("margin", "Маржа, %", "pct"), ("disc_man_pct", "Ручная скидка, %", "pct"),
                      ("ret_pct", "Возвраты, %", "pct"), ("days", "Дней с продажами", "days"),
                      ("per_day", "Выручка в день", "unit")], rows=g)


def sellers(code: str, cur: str = "AMD") -> Reply:
    _, x, _, _ = frames(cur)
    last = last_day(cur)
    a, b = periods.resolve(code, last)
    cx = _cut(x, a, b)
    g = ops.sellers(cx)
    if g.empty:
        return Reply(f"За {esc(periods.label(code, a, b))} нет продаж с продавцом.")
    L = [f"👤 <b>Продавцы · {esc(periods.label(code, a, b))}</b>", ""]
    for i, r in enumerate(g.head(15).itertuples(), 1):
        L.append(f"{i}. <b>{esc(r.seller)}</b> — {fmt.mln(r.rev, cur)} ({r.share:.0f}%) · чеков {fmt.num(r.checks)} · "
                 f"ср. чек {fmt.mln(r.avg_check, cur)} · ручн. скидка {fmt.pct(r.disc_man_pct)}")
    avg_disc = (g["disc_man"].sum() / g["list_vat"].sum() * 100) if g["list_vat"].sum() else None
    hi = g[(g["disc_man_pct"] > (avg_disc or 0) * 1.8) & (g["disc_man_pct"] >= 3) & (g["share"] >= 3)]
    if len(hi):
        L += ["", "💡 Ручная скидка заметно выше средней (" + fmt.pct(avg_disc) + "): "
              + ", ".join(f"{esc(r.seller)} {fmt.pct(r.disc_man_pct)}" for r in hi.itertuples())]
    top = g.head(12)
    png = charts.hbars(top["seller"], top["rev"], f"Продавцы · {periods.label(code, a, b)}",
                       f"выручка без НДС, {U[cur]}", shares=list(top["share"]))

    def excel():
        return (f"Армения_продавцы_{a:%Y-%m-%d}_{b:%Y-%m-%d}.xlsx",
                xl.book([_sellers_sheet(cx, f"{a:%d.%m.%Y}–{b:%d.%m.%Y}", cur)]))
    return Reply("\n".join(L), png, excel)


# ── оплаты в чеках ─────────────────────────────────────────────────────────

def payments(code: str, cur: str = "AMD") -> Reply:
    _, _, _, pay = frames(cur)
    last = last_day(cur)
    a, b = periods.resolve(code, last)
    p = pay[(pay["d"] >= pd.Timestamp(a)) & (pay["d"] <= pd.Timestamp(b))]
    if p.empty or not p["amt"].sum():
        return Reply(f"За {esc(periods.label(code, a, b))} оплат нет.")
    g = p.groupby("method").agg(amt=("amt", "sum"), checks=("checks", "sum")).sort_values("amt", ascending=False)
    tot = g["amt"].sum()
    L = [f"💳 <b>Оплаты в чеках · {esc(periods.label(code, a, b))}</b>", "",
         f"Всего принято: <b>{fmt.money(tot, cur)}</b> (с НДС)", ""]
    for k, r in g.iterrows():
        if r["amt"]:
            L.append(f"• {PAY_LABELS.get(k, k)}: {fmt.money(r['amt'], cur)} — {r['amt'] / tot * 100:.0f}%")
    by_store = p.groupby("store")["amt"].sum().sort_values(ascending=False)
    if len(by_store) > 1:
        L += ["", "По магазинам: " + "; ".join(f"{esc(s)} {fmt.mln(v, cur)}" for s, v in by_store.items())]
    piv = ops.payments(p, "day" if (b - a).days <= 62 else "month")
    png = charts.stacked(piv.index, {k: piv[k] for k in piv.columns}, PAY_COLORS, "Оплаты по способам",
                         f"{fmt.period(a, b)}, {U[cur]} с НДС", PAY_LABELS) if len(piv) > 1 else None

    def excel():
        t = piv.reset_index().rename(columns={"t": "d"})
        cols = [("d", "Дата", "date")] + [(k, PAY_LABELS.get(k, k), "money") for k in piv.columns]
        t["total"] = piv.sum(axis=1).values
        cols.append(("total", "Итого", "money"))
        return (f"Армения_оплаты_{a:%Y-%m-%d}_{b:%Y-%m-%d}.xlsx",
                xl.book([dict(name="Оплаты", title="Оплаты в чеках по способам",
                              subtitle=f"{a:%d.%m.%Y}–{b:%d.%m.%Y}, {S[cur]} с НДС", cols=cols, rows=t)]))
    return Reply("\n".join(L), png, excel)


# ── деньги на счетах и в кассе ─────────────────────────────────────────────

BANK_COLS = [("owner", "Компания", "text"), ("bank", "Банк", "text"), ("account", "Счёт", "text"),
             ("currency", "Валюта", "text"), ("eb", "Остаток в валюте", "money"), ("date", "На дату", "date"),
             ("amd", "В драмах", "money"), ("rub", "В рублях", "money")]


def _bank_sheet(bal) -> dict:
    return dict(name="Остатки денег", title="Остатки на счетах и в кассе",
                subtitle=f"по последним выпискам на {fmt.dday(bal['on'])}; пересчёт по курсу ЦБ РФ",
                cols=BANK_COLS, rows=bal["rows"])


def bank(on: date | None = None) -> Reply:
    bal = fin.balances(on)
    if not bal["rows"]:
        return Reply("🏦 Нет загруженных выписок по армянским компаниям" + (f" на {fmt.dday(on)}." if on else "."))
    L = [f"🏦 <b>Деньги на счетах и в кассе</b> · на {fmt.dday(bal['on'])}", ""]
    for owner, rows in pd.DataFrame(bal["rows"]).groupby("owner", sort=False):
        L.append(f"<b>{esc(owner)}</b>")
        for r in rows.itertuples():
            old = f" <i>(выписка по {r.date:%d.%m})</i>" if r.date and r.date < bal["on"] - timedelta(days=3) else ""
            name = "💵 Касса" if r.cash else f"{esc(r.bank)} ···{esc(str(r.account)[-4:])}"
            conv = f" ≈ {fmt.mln(r.amd, 'AMD')}" if r.currency != "AMD" and r.amd is not None else ""
            L.append(f"  {name}: {fmt.money(r.eb, r.currency)}{conv}{old}")
        L.append(f"  Итого: <b>{fmt.money(rows['amd'].sum(), 'AMD')}</b>")
        L.append("")
    by_cur = pd.DataFrame(bal["rows"]).groupby("currency")["eb"].sum()
    if len(by_cur) > 1:
        L.append("По валютам: " + " · ".join(fmt.money(v, k) for k, v in by_cur.items()))
    L.append(f"<b>Всего: {fmt.money(bal['total_amd'], 'AMD')}</b> ≈ {fmt.money(bal['total_rub'], 'RUB')}")
    amd = bal["fx"].get("AMD")
    if amd:
        L.append(f"<i>Курс ЦБ: 100 ֏ = {fmt.num(amd * 100, 2)} ₽</i>")

    def excel():
        return f"Армения_остатки_денег_{bal['on']:%Y-%m-%d}.xlsx", xl.book([_bank_sheet(bal)])
    return Reply("\n".join(L), None, excel)


# ── движение денег ─────────────────────────────────────────────────────────

def moves(code: str) -> Reply:
    today = date.today()
    a, b = periods.resolve(code, today - timedelta(days=1))
    m = fin.moves(a, b)
    if not m["n"]:
        return Reply(f"💸 За {esc(periods.label(code, a, b))} операций по армянским компаниям нет.")
    it = m["items"]
    L = [f"💸 <b>Движение денег · {esc(periods.label(code, a, b))}</b>", "",
         f"Поступило: <b>{fmt.money(m['inflow'])}</b>",
         f"Списано: <b>{fmt.money(m['outflow'])}</b>",
         f"Сальдо: <b>{fmt.money(m['inflow'] - m['outflow'])}</b>", ""]
    inc = it[it["net"] > 0].sort_values("net", ascending=False).head(6)
    out = it[it["net"] < 0].sort_values("net").head(8)
    if len(inc):
        L.append("<b>Основные поступления</b>")
        L += [f"• {esc(r.item)} — {fmt.mln(r.net)}" for r in inc.itertuples()]
    if len(out):
        L.append("<b>Основные расходы</b>")
        L += [f"• {esc(r.item)} — {fmt.mln(-r.net)}" for r in out.itertuples()]
    if m["unassigned"]:
        L += ["", f"⚠️ Не разнесено по статьям: {m['unassigned']} операций"]
    L.append("<i>в драмах (валюта учёта), по выпискам</i>")
    top = it.head(12)
    png = charts.hbars(top["item"], top["net"], f"Движение денег · {periods.label(code, a, b)}",
                       "сальдо по статьям CF, драм") if len(top) else None

    def excel():
        ops_ = m["ops"].rename(columns={"date": "d"})
        return (f"Армения_движение_денег_{a:%Y-%m-%d}_{b:%Y-%m-%d}.xlsx", xl.book([
            dict(name="По статьям", title="Движение денег по статьям CF", subtitle=f"{a:%d.%m.%Y}–{b:%d.%m.%Y}, ֏",
                 cols=[("item", "Статья", "text"), ("inflow", "Поступления", "money"), ("outflow", "Списания", "money"),
                       ("net", "Сальдо", "money"), ("n", "Операций", "qty")], rows=it),
            dict(name="По контрагентам", title="Движение денег по контрагентам", subtitle=f"{a:%d.%m.%Y}–{b:%d.%m.%Y}, ֏",
                 cols=[("cp", "Контрагент", "text"), ("inflow", "Поступления", "money"), ("outflow", "Списания", "money"),
                       ("net", "Сальдо", "money"), ("n", "Операций", "qty")], rows=m["cps"]),
            dict(name="Операции", title="Операции", subtitle=f"{a:%d.%m.%Y}–{b:%d.%m.%Y}, ֏",
                 cols=[("d", "Дата", "date"), ("cp", "Контрагент", "text"), ("item", "Статья", "text"),
                       ("dt", "Поступление", "money"), ("cr", "Списание", "money")],
                 rows=ops_.sort_values("d")),
        ]))
    return Reply("\n".join(L), png, excel)


# ── займы ──────────────────────────────────────────────────────────────────

LOAN_COLS = [("owner", "Компания", "text"), ("loan_direction_label", "Направление", "text"),
             ("counterparty_name", "Контрагент", "text"), ("contract_number", "Договор", "text"),
             ("contract_date", "Дата договора", "date"), ("currency", "Валюта", "text"),
             ("amount", "Сумма по договору", "money"), ("rate_pct", "Ставка, %", "pct"),
             ("repayment_date", "Срок возврата", "date"), ("days_left", "Дней до возврата", "days"),
             ("total_drawdown", "Выдано всего", "money"), ("total_repaid", "Возвращено тела", "money"),
             ("ending_balance", "Остаток тела", "money"), ("total_interest_accrued", "Начислено %", "money"),
             ("total_interest_repaid", "Уплачено %", "money"), ("interest_balance", "Долг по %", "money"),
             ("total_debt", "Всего долг", "money")]


def loans(show_closed: bool = False) -> Reply:
    df = fin.loans()
    if df.empty:
        return Reply("🤝 Займов по армянским компаниям в расчёте нет.\n\n"
                     "<i>Займ появится здесь, когда у договора займа есть условия и прошёл расчёт начислений.</i>")
    act = df if show_closed else df[~df["closed"]]
    L = [f"🤝 <b>Займы · на {fmt.dday(date.today())}</b>", "",
         f"Действующих: <b>{int((~df['closed']).sum())}</b>" + (f", погашенных: {int(df['closed'].sum())}" if df["closed"].any() else ""), ""]
    for direction, title in (("borrowed", "📥 Мы должны"), ("issued", "📤 Нам должны"), ("unknown", "❔ Направление не определено")):
        part = act[act["loan_direction"] == direction]
        if part.empty:
            continue
        L.append(f"<b>{title}</b> — {len(part)} шт.")
        for cur, pc in part.groupby("currency"):
            L.append(f"  всего {fmt.money(pc['total_debt'].sum(), cur)} (тело {fmt.money(pc['ending_balance'].sum(), cur)}, "
                     f"проценты {fmt.money(pc['interest_balance'].sum(), cur)})")
        for r in part.itertuples():
            due = ""
            if pd.notna(r.repayment_date):
                dl = r.days_left
                due = f"до {r.repayment_date:%d.%m.%Y}" + (f" ⚠️ просрочен на {-dl} дн." if dl < 0 and not r.closed
                                                         else f" (через {dl} дн.)" if dl <= 60 and not r.closed else "")
            rate = f"{fmt.num(r.rate_pct, 2)}%" if r.rate_pct else "без %"
            L.append(f"• <b>{esc(r.counterparty_name)}</b> · № {esc(r.contract_number or '—')}"
                     f"{f' от {r.contract_date:%d.%m.%Y}' if pd.notna(r.contract_date) else ''}")
            L.append(f"   сумма {fmt.money(r.amount, r.currency)} · {rate} · {due or 'срок не указан'}")
            L.append(f"   остаток {fmt.money(r.ending_balance, r.currency)} + % {fmt.money(r.interest_balance, r.currency)}"
                     + (" · погашен" if r.closed else ""))
        L.append("")
    soon = act[(act["days_left"].notna()) & (act["days_left"] <= 30) & (~act["closed"])]
    if len(soon):
        L.append(f"💡 В ближайшие 30 дней срок возврата у {len(soon)} займ(ов) — заложите деньги в план платежей.")

    def excel():
        return f"Армения_займы_{date.today():%Y-%m-%d}.xlsx", xl.book([dict(
            name="Займы", title="Займы армянских компаний", subtitle=f"на {date.today():%d.%m.%Y}",
            cols=LOAN_COLS, rows=df)])
    return Reply("\n".join(L), None, excel)


# ── продажи для мен пака ───────────────────────────────────────────────────

def manpack(cur: str = "AMD") -> Reply:
    m = fin.manpack_months()
    if m.empty:
        return Reply("📒 Файлы продаж из 1С для мен пака ещё не загружены.")
    m = m.tail(13).copy()
    _, x, _, _ = frames("AMD")
    if not x.empty:
        op = x.groupby("month")["rev"].sum()
        m["ops"] = m["period"].map(lambda p: op.get(pd.Timestamp(p)))
        m["diff"] = m["rev"] - m["ops"]
        m["diff_pct"] = (m["diff"] / m["ops"] * 100).where(m["ops"].notna() & (m["ops"] != 0))
    L = ["📒 <b>Продажи для мен пака</b> (файлы 1С, ֏ без НДС)", ""]
    for r in m.itertuples():
        line = f"{fmt.MONTHS[r.period.month - 1][:3]} {r.period.year}: <b>{fmt.mln(r.rev)}</b> · маржа {fmt.pct(r.margin, 0)}"
        if getattr(r, "ops", None) and not pd.isna(r.ops):
            dp = r.diff_pct
            line += f" · к оперативным {'≈ 0%' if abs(dp) < 0.3 else ('+' if dp > 0 else '−') + fmt.num(abs(dp), 1) + '%'}"
        L.append(line)
    L += ["", "<i>«к оперативным» — расхождение с данными хранилища 1С за тот же месяц.</i>"]
    png = charts.bars([f"{fmt.MONTHS[p.month - 1][:3]}\n{p:%y}" for p in m["period"]], m["rev"],
                      "Продажи для мен пака", "по файлам 1С, драм без НДС")

    def excel():
        t = m.assign(label=m["period"].map(lambda p: f"{fmt.MONTHS[p.month - 1]} {p.year}"))
        cols = [("label", "Месяц", "text"), ("rev", "Выручка без НДС", "money"), ("cost", "Себестоимость", "money"),
                ("profit", "Валовая прибыль", "money"), ("margin", "Маржа, %", "pct"), ("ret", "Возвраты", "money"),
                ("qty", "Штук", "qty"), ("checks", "Чеков", "qty")]
        if "ops" in t:
            cols += [("ops", "Оперативные данные", "money"), ("diff", "Расхождение", "money"),
                     ("diff_pct", "Расхождение, %", "pct")]
        return "Армения_мен_пак_продажи.xlsx", xl.book([dict(name="По месяцам", title="Продажи для мен пака",
                                                              subtitle="файлы 1С, ֏ без НДС", cols=cols, rows=t)])
    return Reply("\n".join(L), png, excel)


# ── курс драма ─────────────────────────────────────────────────────────────

def fx_chart(days: int = 90) -> bytes | None:
    from macro.models import CurrencyRate
    rows = list(CurrencyRate.objects.filter(base_currency="RUB", currency="AMD",
                                            date__gte=date.today() - timedelta(days=days))
                .order_by("date").values_list("date", "rate"))
    if len(rows) < 3:
        return None
    ds = [pd.Timestamp(d) for d, _ in rows]
    vs = [float(r) * 100 for _, r in rows]
    return charts.line(ds, vs, "Курс драма к рублю", "ЦБ РФ, рублей за 100 драм")

