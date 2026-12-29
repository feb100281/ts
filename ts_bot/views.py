# ts_bot/views.py
"""Содержимое разделов: картинки, короткий текст, Excel. Продажи — витрины am_dwh, финансы — ts."""
from __future__ import annotations

import calendar
import re
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from gear.app.am_ops import data as ops
from gear.app.am_ops.config import DIM_LABEL, PAY_COLORS, PAY_LABELS

from . import charts, fin, fmt, periods, xl
from .fmt import esc

_prep: dict = {}
_lock = threading.Lock()
S = {"AMD": "֏", "RUB": "₽"}
U = {"AMD": "драм", "RUB": "руб."}          # в картинках: в шрифте нет знака драма
PACK_DEFAULT = "Pack, бумажный пакет, пакет-майка, Թղթե պայուսակ"


@dataclass
class Reply:
    text: str
    pngs: list = field(default_factory=list)
    xlsx: Callable[[], tuple[str, bytes]] | None = None


def today_am() -> date:
    return datetime.now(ZoneInfo("Asia/Yerevan")).date()


# ── данные продаж ──────────────────────────────────────────────────────────

def pack_words() -> list[str]:
    from . import store
    raw = store.kv_get("pack_words") or PACK_DEFAULT
    return [w.strip().lower() for w in raw.split(",") if w.strip()]


def _is_pack(df: pd.DataFrame, words) -> np.ndarray:
    """Упаковка: артикул начинается со слова из списка или слово целиком есть в названии."""
    if df.empty or not words:
        return np.zeros(len(df), dtype=bool)
    art = df["article"].astype(str).str.lower()
    names = (df["name"].astype(str) + " | " + df.get("name_orig", df["name"]).astype(str)).str.lower()
    m = np.zeros(len(df), dtype=bool)
    for w in words:
        m |= art.str.startswith(w).to_numpy()
        m |= names.str.contains(rf"(?<!\w){re.escape(w)}(?!\w)", regex=True).to_numpy()
    return m


def _ru(df: pd.DataFrame, names: dict) -> pd.DataFrame:
    df = df.copy()
    df["name_orig"] = df["name"]
    df["name"] = df["name"].map(lambda n: names.get(n) or n)
    return df


def frames(cur: str = "AMD"):
    with _lock:
        return _frames(cur)


def _frames(cur: str):
    c = ops.load()
    words = tuple(pack_words())
    key = (c["sig"], id(c["sales"]), words)
    if _prep.get("key") != key:
        _prep.clear()
        _prep["key"] = key
        names = fin.name_map()
        s, st = _ru(c["sales"], names), _ru(c["stock"], names)
        s["pack"], st["pack"] = _is_pack(s, words), _is_pack(st, words)
        for col in ("q", "q_sale", "q_ret", "qty"):         # упаковка не завышает штуки и «штук в чеке»
            s.loc[s["pack"], col] = 0.0
        _prep["base"] = (s, st)
    if cur not in _prep:
        s, st = _prep["base"]
        _prep[cur] = (ops.prepare(s, None, {}, None, None, cur), ops.prepare_stock(st, None, {}, cur),
                      ops.prepare_pay(c["pay"], None, None, None, cur))
    x, st, pay = _prep[cur]
    return c, x, st, pay


def last_day(cur: str = "AMD") -> date | None:
    _, x, _, _ = frames(cur)
    return None if x.empty else x["d"].max().date()


def last_full_day(cur: str = "AMD") -> date | None:
    d = last_day(cur)
    return None if d is None else min(d, today_am() - timedelta(days=1))


def _cut(x, a, b):
    return x[(x["d"] >= pd.Timestamp(a)) & (x["d"] <= pd.Timestamp(b))]


def _data_to(c):
    to = ((c.get("sync") or {}).get("last") or {}).get("data_to")
    if isinstance(to, datetime):
        return to
    return datetime.combine(to, datetime.min.time()) if to else None


def _clean(v) -> str:
    """«01.03.03 Верхняя одежда» → «Верхняя одежда»."""
    return re.sub(r"^\d{2}(\.\d{2})+\s+", "", str(v or "")).strip() or "—"


# ── таблица моноширинным шрифтом ───────────────────────────────────────────

def table(head: list[tuple[str, int, str]], rows: list[list[str]]) -> str:
    """head: (заголовок, ширина, '<' или '>'). Ширина под экран телефона ≈ 34 символа."""
    def cell(v, w, a):
        v = str(v)
        if len(v) > w:
            v = v[: w - 1] + "…"
        return v.ljust(w) if a == "<" else v.rjust(w)
    lines = [" ".join(cell(h, w, a) for h, w, a in head)]
    lines += [" ".join(cell(v, w, a) for v, (_, w, a) in zip(r, head)) for r in rows]
    return "<pre>" + esc("\n".join(lines)) + "</pre>"


def k(v) -> str:
    """Тысячи без единиц для таблиц."""
    if v is None or pd.isna(v):
        return "—"
    return fmt.num(v / 1e3)


def p0(v) -> str:
    return "—" if v is None or pd.isna(v) else f"{v:.0f}%"


# ── графики выручки ────────────────────────────────────────────────────────

def pnl_table(x: pd.DataFrame, gran: str) -> pd.DataFrame:
    """По дням / неделям / месяцам: выручка, себестоимость, прибыль, возвраты, маржа, чеки."""
    key = {"day": "d", "week": "week", "month": "month"}[gran]
    g = x.groupby(key).agg(rev=("rev", "sum"), cost=("cogs", "sum"), profit=("profit", "sum"), ret=("ret", "sum"),
                           sale=("sale", "sum"), disc=("disc", "sum"))
    s = x[x["is_sale"]]
    c = s.groupby(key).agg(checks=("doc_number", "nunique"), gross=("gross_vat", "sum"), lv=("list_vat", "sum"))
    g = g.join(c).reset_index().rename(columns={key: "t"}).fillna({"checks": 0, "gross": 0.0, "lv": 0.0})
    if gran == "day" and len(g):
        full = pd.DataFrame({"t": pd.date_range(g["t"].min(), g["t"].max(), freq="D")})
        g = full.merge(g, on="t", how="left").fillna(0.0)
    # себестоимость и прибыль считаем от продаж: столбец = себестоимость + прибыль (без возвратов)
    g["cost_s"] = g["cost"].clip(lower=0)
    g["profit_s"] = (g["rev"] + g["ret"] - g["cost_s"]).clip(lower=0)
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] > 0)
    g["avg_check"] = (g["gross"] / g["checks"]).where(g["checks"] > 0)
    g["disc_pct"] = (g["disc"] / g["lv"] * 100).where(g["lv"] > 0)
    g["ret_pct"] = (g["ret"] / g["sale"] * 100).where(g["sale"] > 0)
    return g


def pnl_chart(g: pd.DataFrame, gran: str, title: str, cur: str) -> bytes | None:
    if g.empty:
        return None
    gg = g.assign(cost=g["cost_s"], profit=g["profit_s"])
    return charts.pnl_frame(gg, gran, title, f"без НДС, {U[cur]} · столбец — продажи: себестоимость + валовая "
                                             f"прибыль; ниже нуля — возвраты; линия — маржа")


# ── план продаж ────────────────────────────────────────────────────────────

def plan_of(month: date) -> float | None:
    from . import plans
    return plans.month(plans.DEFAULT, month)[0]


def plan_line(last: date, mtd_amd: float) -> str:
    """План месяца и недели одной-двумя строками; пусто, если планов нет."""
    from . import plans
    co = plans.DEFAULT
    out = []
    wk = plans.week(co, last)
    if wk:
        mon = plans.monday(last)
        _, xa, _, _ = frames("AMD")
        wfact = _cut(xa, mon, last)["rev"].sum()
        exp = wk * ((last - mon).days + 1) / 7
        out.append(f"🎯 Неделя {mon:%d.%m}–{mon + timedelta(days=6):%d.%m}: {fmt.mln(wfact)} из {fmt.mln(wk)} "
                   f"({wfact / wk * 100:.0f}%), к этому дню по плану {fmt.mln(exp)} — {fmt.delta(fmt.ch(wfact, exp))}")
    plan, src = plans.month(co, last.replace(day=1))
    if plan:
        dim = calendar.monthrange(last.year, last.month)[1]
        left_days = dim - last.day
        done = mtd_amd / plan * 100
        rest = plan - mtd_amd
        exp = plans.to_date(co, last)
        vs = f", к плану на сегодня {fmt.delta(fmt.ch(mtd_amd, exp))}" if exp else ""
        if rest <= 0:
            out.append(f"🎯 План месяца {fmt.mln(plan)} выполнен: {done:.0f}% 🎉")
        else:
            need = f", нужно {fmt.mln(rest / left_days)} в день" if left_days else ""
            out.append(f"🎯 Месяц: {done:.0f}% плана {fmt.mln(plan)}{vs}{need}")
    return "\n".join(out)


# ── сводка ─────────────────────────────────────────────────────────────────

def morning(cur: str = "AMD", with_finance: bool = True, day: date | None = None) -> Reply:
    c, x, st, pay = frames(cur)
    if x.empty:
        return Reply("Пока нет данных продаж: витрины Армении не загружены.")
    day = day or last_full_day(cur)
    xs = x[x["d"] <= pd.Timestamp(day)]
    if xs.empty:
        return Reply(f"Продаж по {fmt.dday(day)} нет.")
    s = ops.summary(xs)
    last = s["last"]
    partial = last.date() >= today_am()
    dk, dp, avg4 = s["day"], s["day_prev"], s["day_avg4"]
    mk, mp_ = s["month"], s["month_prev"]
    pm_a, pm_b = s["month_prev_range"]
    dim = calendar.monthrange(last.year, last.month)[1]
    done_days = last.day - (0.5 if partial else 0)
    forecast = mk["rev"] / done_days * dim if done_days > 0 else None
    pm_full = _cut(x, pm_a, pm_a + pd.offsets.MonthEnd(0))["rev"].sum()
    try:
        fx = fin.amd_fx()
    except Exception:
        fx = None
    rub = (lambda v: f" ≈ {fmt.mln(v * fx['rate'] / 100, 'RUB')}") if fx and cur == "AMD" else (lambda v: "")
    to = _data_to(c)

    def tone(v, inv=False):
        if v is None:
            return None
        if abs(v) < 1:
            return "flat"
        return ("down" if v > 0 else "up") if inv else ("up" if v > 0 else "down")
    d_avg = fmt.ch(dk["rev"], avg4)
    m_ch = fmt.ch(mk["rev"], mp_["rev"])
    when = f"сегодня по {to:%H:%M}" if partial and to else fmt.period(last.date(), last.date())
    tiles = [
        dict(label=f"Выручка · {when}", value=fmt.mln(dk["rev"], cur).replace(" ֏", "").replace(" ₽", ""),
             note=(f"{fmt.delta(d_avg)} к среднему за 4 {fmt.WD[last.weekday()]}" if d_avg is not None else ""),
             tone=tone(d_avg)),
        dict(label=f"Месяц, 1–{last.day} {fmt.MONTHS_GEN[last.month - 1]}",
             value=fmt.mln(mk["rev"], cur).replace(" ֏", "").replace(" ₽", ""),
             note=f"{fmt.delta(m_ch)} к тем же дням" if m_ch is not None else "", tone=tone(m_ch)),
        _forecast_tile(forecast, pm_full, last, cur, tone),
        dict(label="Чеков · средний чек", value=f"{fmt.num(dk['checks'])} · {fmt.mln(dk['avg_check'], cur)}"
             .replace(" ֏", "").replace(" ₽", ""),
             note=f"{fmt.num(dk['upt'], 1)} шт. в чеке" if dk.get("upt") else ""),
        dict(label="Маржа · день / месяц", value=f"{p0(dk['margin'])} / {p0(mk['margin'])}",
             note=(f"{fmt.pp(mk['margin'] - mp_['margin'])} к прошлому месяцу"
                   if mk.get("margin") is not None and mp_.get("margin") is not None else ""),
             tone=tone((mk.get("margin") or 0) - (mp_.get("margin") or 0)) if mp_.get("margin") is not None else None),
        dict(label="Скидка · возвраты", value=f"{p0(dk['disc_pct'])} · {p0(dk['ret_pct'])}",
             note=f"за месяц {p0(mk['disc_pct'])} · {p0(mk['ret_pct'])}"),
    ]
    card = charts.card(f"Армения · продажи {'сегодня' if partial else 'за ' + fmt.day(last.date())}",
                       f"суммы в {'тыс./млн драм' if cur == 'AMD' else 'тыс./млн руб.'} без НДС"
                       + (f" · данные 1С по {to:%d.%m %H:%M}" if to else ""), tiles)
    a35 = last - pd.Timedelta(days=34)
    chart = pnl_chart(pnl_table(_cut(xs, a35, last), "day"), "day", "Выручка за 5 недель", cur)

    L = [f"☀️ <b>Армения · {'сегодня, ' + to.strftime('%H:%M') if partial and to else fmt.period(last.date(), last.date())}</b>", ""]
    L.append(f"💰 <b>{fmt.mln(dk['rev'], cur)}</b>{rub(dk['rev'])} без НДС")
    cmp_ = []
    if dp.get("rev"):
        cmp_.append(f"{fmt.delta(fmt.ch(dk['rev'], dp['rev']))} к {fmt.WD[last.weekday()]} прошлой недели")
    if avg4:
        cmp_.append(f"{fmt.delta(d_avg)} к среднему за 4 таких дня")
    if cmp_:
        L.append(" · ".join(cmp_))
    if dk["brands"]:
        L.append("🏆 " + ", ".join(f"{esc(b)} {p:.0f}%" for b, p in dk["brands"]))
    L.append(f"📅 Месяц: <b>{fmt.mln(mk['rev'], cur)}</b>{rub(mk['rev'])}, прогноз ≈ {fmt.mln(forecast, cur)}")
    mtd_amd = _cut(frames("AMD")[1], last.replace(day=1), last)["rev"].sum() if cur != "AMD" else mk["rev"]
    pl = plan_line(last.date(), mtd_amd)
    if pl:
        L.append(pl)
    p = _cut(pay, last, last)
    if not p.empty and p["amt"].sum():
        g = p.groupby("method")["amt"].sum().sort_values(ascending=False)
        tot = g.sum()
        L.append("💳 " + " · ".join(f"{PAY_LABELS.get(k_, k_)} {v / tot * 100:.0f}%" for k_, v in g.items() if v))
    sl = ops.sellers(_cut(x, last, last))
    if not sl.empty:
        L.append("👤 " + ", ".join(f"{esc(r.seller)} {fmt.mln(r.rev, cur)}" for r in sl.head(3).itertuples()))
    nc = _nocost_line(xs, last, cur)
    if nc:
        L.append(nc)
    low = _low_list(st, 3)
    goods = st[~st["pack"]]
    if not goods.empty:
        sk = ops.stock_kpis(goods)
        L.append(f"📦 Товара {fmt.num(sk['qty'])} шт. на {fmt.mln(sk['cost'], cur)}"
                 + (f", хватит ≈ на {fmt.num(sk['cover'])} дн." if sk["cover"] else ""))
    pk = _pack_low(st)
    bal = None
    if with_finance:
        try:
            bal = fin.balances()
        except Exception:
            bal = None
        if bal and bal["rows"]:
            cash = sum(r["amd"] or 0 for r in bal["rows"] if r["cash"])
            L.append(f"🏦 Деньги на {fmt.dday(bal['last'])}: <b>{fmt.mln(bal['total_amd'], 'AMD')}</b>"
                     f" ≈ {fmt.mln(bal['total_rub'], 'RUB')}" + (f", в кассе {fmt.mln(cash, 'AMD')}" if cash else ""))
    if fx:
        L.append(f"💱 100 ֏ = {fmt.num(fx['rate'], 2)} ₽ · {fmt.delta(fx['d1'], 1)} за день, "
                 f"{fmt.delta(fx['d30'], 1)} за месяц")
    concl = conclusions(s, forecast, pm_full, st, low, pk, fx, cur, to, partial)
    if concl:
        L += ["", "💡 <b>Выводы</b>"] + [f"• {t}" for t in concl]

    def excel():
        return f"Армения_сводка_{last:%Y-%m-%d}.xlsx", morning_xlsx(xs, st, last, cur, bal)
    return Reply("\n".join(L), [b for b in (card, chart) if b], excel)


def _nocost_line(xs, last, cur) -> str:
    """«❓ Без себестоимости: вчера 3 арт. на 45 тыс ֏ (4% выручки), за месяц 2,1%» — если такие продажи были."""
    day = xs[xs["d"] == last]
    mon = xs[xs["d"] >= last.replace(day=1)]
    dm, mm = day[~day["cost_known"]], mon[~mon["cost_known"]]
    if mm.empty or not mon["rev"].sum():
        return ""
    m_share = mm["rev"].sum() / mon["rev"].sum() * 100
    if m_share < 0.1 and dm.empty:
        return ""
    parts = []
    if not dm.empty and day["rev"].sum():
        parts.append(f"за день {dm['article'].nunique()} арт. на {fmt.mln(dm['rev'].sum(), cur)} "
                     f"({fmt.num(dm['rev'].sum() / day['rev'].sum() * 100, 1)}% выручки)")
    parts.append(f"за месяц {fmt.num(m_share, 1)}% выручки")
    return "❓ Продано без себестоимости: " + ", ".join(parts) + " — маржа по ним завышена"


def _forecast_tile(forecast, pm_full, last, cur, tone) -> dict:
    plan = plan_of(last.date().replace(day=1))
    val = fmt.mln(forecast, cur).replace(" ֏", "").replace(" ₽", "")
    if plan and cur == "AMD" and forecast:
        f = fmt.ch(forecast, plan)
        return dict(label="Прогноз на месяц · к плану", value=val, note=f"{fmt.delta(f)} к плану {fmt.mln(plan)}",
                    tone=tone(f), bar=charts.C["navy"])
    return dict(label="Прогноз на месяц", value=val,
                note=(f"{fmt.delta(fmt.ch(forecast, pm_full))} к прошлому месяцу" if pm_full else ""),
                tone=tone(fmt.ch(forecast, pm_full)), bar=charts.C["navy"])


def _low_list(st, n=3) -> list[str]:
    if st.empty:
        return []
    a = ops.stock_by_article(st[~st["pack"]])
    a = a[(a["status"].isin(["low", "out"])) & (a["sold_28"] >= 3)].sort_values("sold_28", ascending=False)
    return [f"{esc(r.name[:28])}{' · ' + esc(r.brand) if r.brand else ''}, арт. {esc(r.article)} — "
            f"{fmt.num(max(r.on_hand, 0))} шт." for r in a.head(n).itertuples()]


def _pack_low(st) -> list[str]:
    p = st[st["pack"]]
    if p.empty:
        return []
    g = p.groupby("article").agg(name=("name", "first"), on_hand=("on_hand", "sum"), sold_28=("sold_28", "sum"))
    g["days"] = (g["on_hand"].clip(lower=0) / (g["sold_28"] / 28)).where(g["sold_28"] > 0)
    g = g[g["days"].notna() & (g["days"] < 7) & (g["sold_28"] >= 28)].sort_values("days")
    return [f"{esc(r.name[:24])}: {fmt.num(max(r.on_hand, 0))} шт., хватит ≈ на {fmt.num(r.days)} дн."
            for r in g.itertuples()]


def conclusions(s, forecast, pm_full, st, low, pk, fx, cur, to, partial) -> list[str]:
    """Короткие выводы по правилам: только то, что заметно отличается от обычного."""
    out = []
    last = s["last"]
    dk, avg4 = s["day"], s["day_avg4"]
    d = fmt.ch(dk["rev"], avg4)
    if d is not None and abs(d) >= 15 and not partial:
        out.append(f"Выручка {'выше' if d > 0 else 'ниже'} обычного для {fmt.WD[last.weekday()]} на {abs(d):.0f}%"
                   + (" — проверьте, не было ли сбоя выгрузки." if d < -40 else "."))
    if forecast and pm_full:
        f = fmt.ch(forecast, pm_full)
        if abs(f) >= 5:
            out.append(f"Месяц идёт {'лучше' if f > 0 else 'хуже'} прошлого: при текущем темпе ≈ "
                       f"{fmt.mln(forecast, cur)} ({fmt.delta(f)}).")
    mk, mp_ = s["month"], s["month_prev"]
    if mk.get("margin") is not None and mp_.get("margin") is not None:
        dm = mk["margin"] - mp_["margin"]
        if abs(dm) >= 2:
            dd = (mk.get("disc_pct") or 0) - (mp_.get("disc_pct") or 0)
            out.append(f"Маржа месяца {fmt.pp(dm)}" + (f", скидка {fmt.pp(dd)}" if abs(dd) >= 1 else "") + ".")
    if mk.get("ret_pct") and mk["ret_pct"] >= 8:
        out.append(f"Возвраты в месяце {fmt.pct(mk['ret_pct'])} от продаж — выше обычного.")
    if mk.get("avg_check") and mp_.get("avg_check"):
        a = fmt.ch(mk["avg_check"], mp_["avg_check"])
        ck = fmt.ch(mk["checks"], mp_["checks"])
        if a is not None and ck is not None and abs(a) >= 7 and abs(ck) >= 7 and (a > 0) != (ck > 0):
            out.append(f"Чеков {fmt.delta(ck)}, средний чек {fmt.delta(a)} — "
                       f"{'покупателей больше, покупают дешевле' if ck > 0 else 'покупателей меньше, но берут дороже'}.")
    if low:
        out.append("Заканчивается ходовое: " + "; ".join(low) + ".")
    if pk:
        out.append("Упаковки мало: " + "; ".join(pk[:3]) + ".")
    goods = st[~st["pack"]] if not st.empty else st
    if not goods.empty:
        sk = ops.stock_kpis(goods)
        if sk["cost"] and sk["dead_cost"] / sk["cost"] >= 0.15:
            out.append(f"Залежалось (нет продаж 90+ дн.) {fmt.pct(sk['dead_cost'] / sk['cost'] * 100, 0)} "
                       f"товара — {fmt.mln(sk['dead_cost'], cur)}.")
    if fx and fx.get("d30") is not None and abs(fx["d30"]) >= 2:
        out.append(f"Драм за месяц {'подорожал' if fx['d30'] > 0 else 'подешевел'} к рублю на "
                   f"{fmt.num(abs(fx['d30']), 1)}% — в рублях для мен пака выручка "
                   f"{'выше' if fx['d30'] > 0 else 'ниже'} при тех же продажах в драмах.")
    if to and (datetime.now() - to).days >= 2:
        out.append(f"⚠️ Новых данных из 1С нет с {to:%d.%m} — проверьте выгрузку в хранилище.")
    return out[:7]


def morning_xlsx(x, st, last, cur, bal) -> bytes:
    a = last - pd.Timedelta(days=34)
    m0 = last.replace(day=1)
    sba = _sba(st)
    sheets = [
        dict(name="По дням", title="Армения · продажи по дням",
             subtitle=f"{a:%d.%m.%Y}–{last:%d.%m.%Y}, {S[cur]} без НДС", cols=PNL_COLS,
             rows=_pnl_rows(pnl_table(_cut(x, a, last), "day"), "day")),
        _dim_sheet(_cut(x, m0, last), "brand", f"{m0:%d.%m}–{last:%d.%m.%Y}", cur),
        _sellers_sheet(_cut(x, m0, last), f"{m0:%d.%m}–{last:%d.%m.%Y}", cur),
        _stock_sheet(sba, "low", cur),
    ]
    if bal and bal["rows"]:
        sheets.append(_bank_sheet(bal))
    return xl.book(sheets)


# ── продажи ────────────────────────────────────────────────────────────────

PNL_COLS = [("label", "Период", "text"), ("rev", "Выручка без НДС", "money"), ("cost", "Себестоимость", "money"),
            ("profit", "Валовая прибыль", "money"), ("margin", "Маржа, %", "pct"), ("ret", "Возвраты", "money"),
            ("checks", "Чеков", "qty"), ("avg_check", "Средний чек", "unit"), ("disc_pct", "Скидка, %", "pct")]


def _label(t, gran) -> str:
    if gran == "day":
        return f"{t:%d.%m.%Y} {fmt.WD[t.weekday()]}"
    if gran == "week":
        return f"{t:%d.%m}–{t + pd.Timedelta(days=6):%d.%m.%Y}"
    return f"{fmt.MONTHS[t.month - 1]} {t.year}"


def _pnl_rows(g, gran):
    return g.assign(label=g["t"].map(lambda t: _label(t, gran)))


def sales(code: str, cur: str = "AMD") -> Reply:
    _, x, _, _ = frames(cur)
    last = last_day(cur)
    if last is None:
        return Reply("Нет данных продаж.")
    a, b = periods.resolve(code, last)
    cur_x = _cut(x, a, b)
    n = (b - a).days + 1
    pa, pb = a - timedelta(days=n), a - timedelta(days=1)
    if code in ("pm", "m") or (a.day == 1 and code.startswith("c") and b.day >= 28):
        pa = periods.add_months(a, -1)
        pb = min(pa + timedelta(days=(b - a).days), a - timedelta(days=1))
    k_, kp = ops.kpis(cur_x), ops.kpis(_cut(x, pa, pb))
    label = periods.label(code, a, b)
    if cur_x.empty:
        return Reply(f"📊 За {esc(label)} продаж нет.")

    def tone(v, inv=False):
        if v is None:
            return None
        return "flat" if abs(v) < 1 else (("down" if v > 0 else "up") if inv else ("up" if v > 0 else "down"))
    m = lambda v: fmt.mln(v, cur).replace(" ֏", "").replace(" ₽", "")  # noqa: E731
    dr, dpf = fmt.ch(k_["rev"], kp["rev"]), fmt.ch(k_["profit"], kp["profit"])
    dm = (k_["margin"] - kp["margin"]) if k_.get("margin") is not None and kp.get("margin") is not None else None
    dc, da = fmt.ch(k_["checks"], kp["checks"]), fmt.ch(k_["avg_check"], kp["avg_check"])
    dd = (k_["disc_pct"] - kp["disc_pct"]) if k_.get("disc_pct") is not None and kp.get("disc_pct") is not None else None
    days_n = cur_x["d"].nunique()
    tiles = [dict(label="Выручка без НДС", value=m(k_["rev"]), note=fmt.delta(dr), tone=tone(dr)),
             dict(label="Валовая прибыль", value=m(k_["profit"]), note=fmt.delta(dpf), tone=tone(dpf)),
             dict(label="Маржа", value=p0(k_["margin"]), note=fmt.pp(dm) if dm is not None else "", tone=tone(dm)),
             dict(label="Чеков", value=fmt.num(k_["checks"]), note=fmt.delta(dc), tone=tone(dc)),
             dict(label="Средний чек", value=m(k_["avg_check"]), note=fmt.delta(da), tone=tone(da)),
             dict(label="Скидка · возвраты", value=f"{p0(k_['disc_pct'])} · {p0(k_['ret_pct'])}",
                  note=fmt.pp(dd) + " скидка" if dd is not None else "", tone=tone(dd, inv=True))]
    card = charts.card(f"Продажи · {label}", f"в {'драмах' if cur == 'AMD' else 'рублях'} · сравнение с "
                       f"{pa:%d.%m}–{pb:%d.%m.%Y}", tiles)
    gran = "day" if n <= 62 else "week" if n <= 120 else "month"
    g = pnl_table(cur_x, gran)
    chart = pnl_chart(g, gran, f"Выручка по {'дням' if gran == 'day' else 'неделям' if gran == 'week' else 'месяцам'}", cur) \
        if len(g) > 1 else None
    L = [f"📊 <b>Продажи · {esc(label)}</b>",
         f"Выручка <b>{fmt.money(k_['rev'], cur)}</b> {fmt.delta(dr)} · прибыль {fmt.mln(k_['profit'], cur)}"
         + (f" · в день {fmt.mln(k_['rev'] / days_n, cur)}" if n > 1 and days_n else "")]
    if code == "m":
        pl = plan_line(b, _cut(frames("AMD")[1], a, b)["rev"].sum())
        if pl:
            L.append(pl)
    if k_.get("cost_known") is not None and k_["cost_known"] < 97:
        L.append(f"<i>Себестоимость есть у {k_['cost_known']:.0f}% строк — маржа может быть выше реальной.</i>")
    L.append("<i>Динамика за 5 недель, 13 недель и 13 месяцев — кнопками ниже.</i>")

    def excel():
        gx = _pnl_rows(pnl_table(cur_x, "day"), "day")
        sheets = [dict(name="По дням", title="Армения · продажи по дням",
                       subtitle=f"{a:%d.%m.%Y}–{b:%d.%m.%Y}, {S[cur]} без НДС", cols=PNL_COLS, rows=gx)]
        if n > 35:
            sheets.insert(0, dict(name="По месяцам", title="Продажи по месяцам", subtitle=f"{S[cur]} без НДС",
                                  cols=PNL_COLS, rows=_pnl_rows(pnl_table(cur_x, "month"), "month")))
        st_ = cur_x.groupby("store").agg(rev=("rev", "sum"), profit=("profit", "sum")).reset_index()
        st_["margin"] = (st_["profit"] / st_["rev"] * 100).where(st_["rev"] != 0)
        sheets.append(dict(name="По магазинам", title="Продажи по магазинам", subtitle=f"{a:%d.%m.%Y}–{b:%d.%m.%Y}",
                           cols=[("store", "Магазин", "text"), ("rev", "Выручка без НДС", "money"),
                                 ("profit", "Валовая прибыль", "money"), ("margin", "Маржа, %", "pct")], rows=st_))
        return f"Армения_продажи_{a:%Y-%m-%d}_{b:%Y-%m-%d}.xlsx", xl.book(sheets)
    return Reply("\n".join(L), [b_ for b_ in (card, chart) if b_], excel)


def trend(gran: str, cur: str = "AMD") -> Reply:
    """Динамика: 5 недель по дням, 13 недель, 13 месяцев — график и таблица."""
    _, x, _, _ = frames(cur)
    last = last_day(cur)
    if last is None:
        return Reply("Нет данных продаж.")
    lt = pd.Timestamp(last)
    a = {"day": lt - pd.Timedelta(days=34),
         "week": lt - pd.Timedelta(days=lt.weekday() + 7 * 12),
         "month": pd.Timestamp(periods.add_months(last.replace(day=1), -12))}[gran]
    xx = _cut(x, a, lt)
    g = pnl_table(xx, gran)
    title = {"day": "по дням, 5 недель", "week": "по неделям, 13 недель", "month": "по месяцам, 13 месяцев"}[gran]
    chart = pnl_chart(g, gran, f"Выручка {title}", cur)
    rows = []
    for r in g.iloc[::-1].head(14 if gran == "day" else 13).itertuples():
        lab = (f"{r.t:%d.%m} {fmt.WD[r.t.weekday()]}" if gran == "day" else f"{r.t:%d.%m.%y}" if gran == "week"
               else f"{fmt.MONTHS[r.t.month - 1][:3]} {r.t:%y}")
        rows.append([lab, k(r.rev), p0(r.margin), fmt.num(r.checks), k(r.avg_check)])
    t = table([("", 9, "<"), (f"тыс{S[cur]}", 7, ">"), ("марж", 4, ">"), ("чек", 4, ">"), ("ср.ч", 5, ">")], rows)
    L = [f"📈 <b>Динамика · {title}</b>", t]
    if gran == "day":
        L.append("<i>в таблице — последние 14 дней</i>")

    def excel():
        return (f"Армения_динамика_{gran}.xlsx",
                xl.book([dict(name="Динамика", title=f"Продажи {title}", subtitle=f"{S[cur]} без НДС",
                              cols=PNL_COLS, rows=_pnl_rows(g, gran))]))
    return Reply("\n".join(L), [chart] if chart else [], excel)


# ── бренды и категории ─────────────────────────────────────────────────────

DIMS = ["brand", "tg", "collection", "division", "gender", "category"]


def _dim_sheet(x, dim, sub, cur) -> dict:
    g = ops.grouped(x, [dim])
    g[dim] = g[dim].map(_clean)
    return dict(name=DIM_LABEL[dim], title=f"Продажи · {DIM_LABEL[dim]}", subtitle=f"{sub}, {S[cur]} без НДС",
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
    label = periods.label(code, a, b)
    cx = _cut(x, a, b)
    g = ops.grouped(cx, [dim])
    empty = g[dim].fillna("").eq("")
    if g.empty or empty.all():
        return Reply(f"🏷 {DIM_LABEL[dim]}: в 1С это поле не заполнено за {esc(label)}.")
    g = g[~empty]
    g["lab"] = g[dim].map(_clean)
    n, pa = (b - a).days + 1, None
    prev = ops.grouped(_cut(x, a - timedelta(days=n), a - timedelta(days=1)), [dim]).set_index(dim)["rev"]
    g["dyn"] = g.apply(lambda r: fmt.ch(r.rev, prev.get(getattr(r, dim))), axis=1)
    top = g.head(12)
    png = charts.hbars(top["lab"], top["rev"], f"{DIM_LABEL[dim]} · {label}",
                       f"выручка без НДС, {U[cur]} · доля в выручке; справа — маржа",
                       shares=list(top["share"]), margins=list(top["margin"]))
    rows = [[r.lab, k(r.rev), p0(r.share), p0(r.margin), (fmt.delta(r.dyn).replace(" ", "") if r.dyn is not None else "")]
            for r in g.head(15).itertuples()]
    t = table([("", 12, "<"), (f"тыс{S[cur]}", 6, ">"), ("доля", 4, ">"), ("марж", 4, ">"), ("дин.", 5, ">")], rows)
    L = [f"🏷 <b>{DIM_LABEL[dim]} · {esc(label)}</b>", t]
    rest = g.iloc[15:]
    if len(rest):
        L.append(f"…ещё {len(rest)} на {fmt.mln(rest['rev'].sum(), cur)} — в Excel")
    grow = g[(g["share"] >= 2) & g["dyn"].notna()].sort_values("dyn")
    if len(grow) >= 2:
        up, dn = grow.iloc[-1], grow.iloc[0]
        tips = []
        if up["dyn"] >= 15:
            tips.append(f"растёт {esc(up['lab'])} {fmt.delta(up['dyn'])}")
        if dn["dyn"] <= -15:
            tips.append(f"падает {esc(dn['lab'])} {fmt.delta(dn['dyn'])}")
        low_m = g[(g["share"] >= 3) & (g["margin"] < 25)]
        if len(low_m):
            tips.append("низкая маржа: " + ", ".join(f"{esc(v)} {p0(m_)}" for v, m_ in zip(low_m["lab"], low_m["margin"])))
        if tips:
            L.append("💡 " + "; ".join(tips) + f" (к {a - timedelta(days=n):%d.%m}–{a - timedelta(days=1):%d.%m})")
    _ = pa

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
    return Reply("\n".join(L), [png], excel)


# ── остатки товара ─────────────────────────────────────────────────────────

ST_COLS = [("store", "Магазин", "text"), ("article", "Артикул", "text"), ("name", "Наименование", "text"),
           ("brand", "Бренд", "text"), ("tg", "TG", "text"), ("size", "Размеры", "text"),
           ("on_hand", "Остаток, шт.", "qty"), ("sold_28", "Продано 28 дн.", "qty"), ("sold_90", "Продано 90 дн.", "qty"),
           ("cover", "Хватит, дн.", "days"), ("last_sale", "Последняя продажа", "date"),
           ("cost_unit", "Себест. ед.", "unit"), ("stock_cost", "Остаток по себест.", "money"),
           ("stock_retail", "Остаток в рознице", "money")]
ST_TITLE = {"low": "Заканчивается", "out": "Нет в наличии", "dead": "Залежалось", "all": "Все остатки",
            "pack": "Упаковка"}


def _stock_sheet(sba, status, cur) -> dict:
    if status == "pack":
        a = sba[sba["pack"]]
    else:
        a = sba[~sba["pack"]]
        a = a[a["on_hand"] > 0] if status == "all" else a[a["status"] == status]
    a = a.sort_values("sold_28" if status in ("low", "out", "pack") else "stock_cost", ascending=False)
    return dict(name=ST_TITLE[status], title=f"Остатки · {ST_TITLE[status]}", subtitle=f"{S[cur]}, по артикулам",
                cols=ST_COLS, rows=a)


def _sba(st):
    a = ops.stock_by_article(st)
    pk = st.groupby(["store", "article"])["pack"].first()
    a["pack"] = [pk.get((s_, a_), False) for s_, a_ in zip(a["store"], a["article"])]
    return a


def stock(cur: str = "AMD") -> Reply:
    _, _, st, _ = frames(cur)
    if st.empty:
        return Reply("Нет данных об остатках.")
    goods = st[~st["pack"]]
    k_ = ops.stock_kpis(goods)
    sba = _sba(st)
    a = sba[~sba["pack"]]
    m = lambda v: fmt.mln(v, cur).replace(" ֏", "").replace(" ₽", "")  # noqa: E731
    tiles = [dict(label="Товара, шт.", value=fmt.num(k_["qty"]), note=f"{fmt.num(k_['skus'])} позиций"),
             dict(label="По себестоимости", value=m(k_["cost"]), note=f"в рознице {m(k_['retail'])}"),
             dict(label="Хватит при текущих продажах", value=f"{fmt.num(k_['cover'])} дн." if k_["cover"] else "—",
                  bar=charts.C["navy"]),
             dict(label="Заканчивается (<14 дн.)", value=fmt.num(k_["low"]), note="позиций", tone="down" if k_["low"] else None,
                  bar=charts.C["margin"]),
             dict(label="Нет, но продавалось за 28 дн.", value=fmt.num(k_["out"]), note="позиций",
                  tone="down" if k_["out"] else None, bar=charts.C["ret"]),
             dict(label="Залежалось (90+ дн.)", value=fmt.num(k_["dead"]), note=f"на {m(k_['dead_cost'])}",
                  bar=charts.C["cost"])]
    card = charts.card("Остатки товара", f"в {'драмах' if cur == 'AMD' else 'рублях'} · без упаковки · "
                       "магазины и склады", tiles)
    by_b = goods.groupby("brand")["stock_cost"].sum().sort_values(ascending=False)
    by_b = by_b[by_b.index != ""].head(10)
    png = charts.hbars(by_b.index, by_b.values, "Остаток по брендам", f"по себестоимости, {U[cur]}",
                       shares=list(by_b.values / k_["cost"] * 100) if k_["cost"] else None) if len(by_b) else None
    L = ["📦 <b>Остатки товара</b>"]
    hot = a[a["status"].isin(["low", "out"])].sort_values("sold_28", ascending=False).head(8)
    if len(hot):
        L += ["", "🔻 <b>Ходовое, что заканчивается</b>"]
        for r in hot.itertuples():
            L.append(f"• {esc(r.name[:34])} · {esc(r.brand)} · арт. {esc(r.article)}\n"
                     f"   осталось {fmt.num(max(r.on_hand, 0))} шт., продано за 28 дн. {fmt.num(r.sold_28)}")
    dead = a[a["status"] == "dead"].sort_values("stock_cost", ascending=False).head(5)
    if len(dead):
        L += ["", "💤 <b>Залежалось дороже всего</b>"]
        for r in dead.itertuples():
            ls = f"последняя продажа {r.last_sale:%d.%m.%Y}" if pd.notna(r.last_sale) else "продаж не было"
            nm = r.name[:34] if r.name and r.name != r.article else "без названия в 1С"
            L.append(f"• {esc(nm)} · {esc(r.brand or '—')} · арт. {esc(r.article)}\n"
                     f"   {fmt.num(r.on_hand)} шт. на {fmt.mln(r.stock_cost, cur)}, {ls}")
    pk = _pack_low(st)
    p_all = st[st["pack"]]
    if len(p_all):
        L += ["", f"🛍 <b>Упаковка</b> (не входит в цифры выше): {fmt.num(p_all['on_hand'].clip(lower=0).sum())} шт."]
        L += [f"• {t}" for t in pk] if pk else ["запаса больше чем на неделю"]
    if k_["no_cost"]:
        L.append(f"\n<i>Без себестоимости в 1С: {k_['no_cost']} строк остатка.</i>")
    L.append("<i>Остатки — на текущий момент (последняя загрузка из 1С).</i>")

    def excel():
        return ("Армения_остатки.xlsx", xl.book([_stock_sheet(sba, s_, cur) for s_ in ("low", "out", "dead", "all", "pack")]))
    return Reply("\n".join(L), [b for b in (card, png) if b], excel)


def stock_on(d: date, cur: str = "AMD") -> Reply:
    snap, df = fin.stock_on(d)
    if snap is None or df.empty:
        first = (fin.stock_dates() or [None])[-1]
        return Reply("📦 Остатков на эту дату нет. Снимки остатков на конец дня копятся с ночи после запуска"
                     + (f", первый — на {fmt.dday(first)}." if first else "."))
    names = fin.name_map()
    df = _ru(df, names)
    df["pack"] = _is_pack(df, pack_words())
    k_ = 1.0 if cur == "AMD" else df["rate_rub"].fillna(df["rate_rub"].mean())
    on = df["on_hand"].clip(lower=0)
    df["stock_cost"] = on * df["cost_unit"].fillna(0) * k_
    df["stock_retail"] = on * df["retail_price"].fillna(0) * k_
    goods = df[~df["pack"]]
    m = lambda v: fmt.mln(v, cur).replace(" ֏", "").replace(" ₽", "")  # noqa: E731
    tiles = [dict(label="Товара, шт.", value=fmt.num(goods["on_hand"].clip(lower=0).sum()),
                  note=f"{fmt.num((goods['on_hand'] > 0).sum())} артикулов"),
             dict(label="По себестоимости", value=m(goods["stock_cost"].sum())),
             dict(label="В рознице", value=m(goods["stock_retail"].sum()), bar=charts.C["navy"])]
    card = charts.card(f"Остатки на конец {fmt.day(snap)}", f"в {'драмах' if cur == 'AMD' else 'рублях'} · без упаковки",
                       tiles)
    by_b = goods.groupby("brand")["stock_cost"].sum().sort_values(ascending=False)
    by_b = by_b[by_b.index != ""].head(10)
    tot = goods["stock_cost"].sum()
    png = charts.hbars(by_b.index, by_b.values, f"Остаток по брендам на {fmt.dday(snap)}", f"по себестоимости, {U[cur]}",
                       shares=list(by_b.values / tot * 100) if tot else None) if len(by_b) else None
    L = [f"📦 <b>Остатки на конец {fmt.day(snap)} {snap.year}</b>"]
    if snap != d:
        L.append(f"<i>На {fmt.dday(d)} снимка нет — показан ближайший раньше.</i>")
    rows = [[_clean(b_), k(v)] for b_, v in by_b.items()]
    if rows:
        L.append(table([("бренд", 20, "<"), (f"тыс{S[cur]}", 11, ">")], rows))

    def excel():
        cols = [("store", "Магазин", "text"), ("article", "Артикул", "text"), ("name", "Наименование", "text"),
                ("brand", "Бренд", "text"), ("tg", "TG", "text"), ("collection", "Коллекция", "text"),
                ("on_hand", "Остаток, шт.", "qty"), ("cost_unit", "Себест. ед.", "unit"),
                ("stock_cost", "Остаток по себест.", "money"), ("stock_retail", "Остаток в рознице", "money")]
        return (f"Армения_остатки_{snap:%Y-%m-%d}.xlsx", xl.book([
            dict(name="Товар", title=f"Остатки на конец {snap:%d.%m.%Y}", subtitle=f"{S[cur]}, по артикулам",
                 cols=cols, rows=goods.sort_values("stock_cost", ascending=False)),
            dict(name="Упаковка", title=f"Упаковка на конец {snap:%d.%m.%Y}", subtitle="шт.",
                 cols=cols, rows=df[df["pack"]])]))
    return Reply("\n".join(L), [b_ for b_ in (card, png) if b_], excel)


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
    label = periods.label(code, a, b)
    cx = _cut(x, a, b)
    g = ops.sellers(cx)
    if g.empty:
        return Reply(f"За {esc(label)} нет продаж с продавцом.")
    top = g.head(12)
    png = charts.hbars(top["seller"], top["rev"], f"Продавцы · {label}", f"выручка без НДС, {U[cur]} · доля; справа — маржа",
                       shares=list(top["share"]), margins=list(top["margin"]))
    rows = [[r.seller, k(r.rev), fmt.num(r.checks), k(r.avg_check), f"{r.disc_man_pct:.1f}%" if pd.notna(r.disc_man_pct) else "—"]
            for r in g.head(15).itertuples()]
    t = table([("", 11, "<"), (f"тыс{S[cur]}", 6, ">"), ("чек", 4, ">"), ("ср.ч", 5, ">"), ("р.ск", 5, ">")], rows)
    L = [f"👤 <b>Продавцы · {esc(label)}</b>", t, "<i>ср.ч — средний чек, тыс.; р.ск — ручная скидка</i>"]
    avg_disc = (g["disc_man"].sum() / g["list_vat"].sum() * 100) if g["list_vat"].sum() else None
    hi = g[(g["disc_man_pct"] > (avg_disc or 0) * 1.8) & (g["disc_man_pct"] >= 3) & (g["share"] >= 3)]
    if len(hi):
        L.append("💡 Ручная скидка заметно выше средней (" + fmt.pct(avg_disc) + "): "
                 + ", ".join(f"{esc(r.seller)} {fmt.pct(r.disc_man_pct)}" for r in hi.itertuples()))

    def excel():
        return (f"Армения_продавцы_{a:%Y-%m-%d}_{b:%Y-%m-%d}.xlsx",
                xl.book([_sellers_sheet(cx, f"{a:%d.%m.%Y}–{b:%d.%m.%Y}", cur)]))
    return Reply("\n".join(L), [png], excel)


# ── оплаты в чеках ─────────────────────────────────────────────────────────

def payments(code: str, cur: str = "AMD") -> Reply:
    _, _, _, pay = frames(cur)
    last = last_day(cur)
    a, b = periods.resolve(code, last)
    label = periods.label(code, a, b)
    p = pay[(pay["d"] >= pd.Timestamp(a)) & (pay["d"] <= pd.Timestamp(b))]
    if p.empty or not p["amt"].sum():
        return Reply(f"За {esc(label)} оплат нет.")
    g = p.groupby("method").agg(amt=("amt", "sum"), checks=("checks", "sum")).sort_values("amt", ascending=False)
    g = g[g["amt"] > 0]
    tot = g["amt"].sum()
    donut = charts.donut([PAY_LABELS.get(k_, k_) for k_ in g.index], list(g["amt"]),
                         [PAY_COLORS.get(k_, charts.C["muted"]) for k_ in g.index], f"Оплаты · {label}",
                         f"с НДС, {U[cur]}", center=fmt.mln(tot, cur).replace(" ֏", "").replace(" ₽", ""))
    piv = ops.payments(p, "day" if (b - a).days <= 62 else "month")
    bars = charts.stacked(piv.index, {k_: piv[k_] for k_ in piv.columns}, PAY_COLORS, "Оплаты по дням",
                          f"с НДС, {U[cur]}", PAY_LABELS) if len(piv) > 1 else None
    rows = [[PAY_LABELS.get(k_, k_), k(r["amt"]), p0(r["amt"] / tot * 100)] for k_, r in g.iterrows()]
    L = [f"💳 <b>Оплаты в чеках · {esc(label)}</b>", f"Принято <b>{fmt.money(tot, cur)}</b> с НДС",
         table([("", 12, "<"), (f"тыс{S[cur]}", 9, ">"), ("доля", 5, ">")], rows)]
    by_store = p.groupby("store")["amt"].sum().sort_values(ascending=False)
    if len(by_store) > 1:
        L.append("По магазинам: " + "; ".join(f"{esc(s_)} {fmt.mln(v, cur)}" for s_, v in by_store.items()))

    def excel():
        t = piv.reset_index().rename(columns={"t": "d"})
        cols = [("d", "Дата", "date")] + [(k_, PAY_LABELS.get(k_, k_), "money") for k_ in piv.columns]
        t["total"] = piv.sum(axis=1).values
        cols.append(("total", "Итого", "money"))
        return (f"Армения_оплаты_{a:%Y-%m-%d}_{b:%Y-%m-%d}.xlsx",
                xl.book([dict(name="Оплаты", title="Оплаты в чеках по способам",
                              subtitle=f"{a:%d.%m.%Y}–{b:%d.%m.%Y}, {S[cur]} с НДС", cols=cols, rows=t)]))
    return Reply("\n".join(L), [b_ for b_ in (donut, bars) if b_], excel)


# ── деньги на счетах и в кассе ─────────────────────────────────────────────

BANK_COLS = [("owner", "Компания", "text"), ("bank", "Банк", "text"), ("account", "Счёт", "text"),
             ("currency", "Валюта", "text"), ("eb", "Остаток в валюте", "unit"), ("date", "На дату", "date"),
             ("amd", "В драмах", "money"), ("rub", "В рублях", "money")]


def _bank_sheet(bal) -> dict:
    rows = sorted(bal["rows"], key=lambda r: abs(r["eb"] or 0) < 0.005)
    return dict(name="Остатки денег", title="Остатки на счетах и в кассе",
                subtitle=f"по последним выпискам на {fmt.dday(bal['on'])}; пересчёт по курсу ЦБ РФ",
                cols=BANK_COLS, rows=rows)


def bank(on: date | None = None) -> Reply:
    bal = fin.balances(on)
    if not bal["rows"]:
        return Reply("🏦 Нет загруженных выписок по армянским компаниям" + (f" на {fmt.dday(on)}." if on else "."))
    df = pd.DataFrame(bal["rows"])
    nz = df[df["eb"].abs() >= 0.005]
    hidden = len(df) - len(nz)
    L = [f"🏦 <b>Деньги на счетах и в кассе</b> · на {fmt.dday(bal['on'])}", ""]
    for owner, rows in nz.groupby("owner", sort=False):
        L.append(f"<b>{esc(owner)}</b>")
        for r in rows.sort_values("amd", ascending=False).itertuples():
            old = f" <i>· выписка по {r.date:%d.%m}</i>" if r.date and r.date < bal["on"] - timedelta(days=3) else ""
            name = "💵 Касса" if r.cash else f"{esc(r.bank.title())} ···{esc(str(r.account)[-4:])}"
            conv = f" (≈ {fmt.mln(r.amd, 'AMD')})" if r.currency != "AMD" and r.amd is not None else ""
            L.append(f"  {name}: <b>{fmt.money(r.eb, r.currency)}</b>{conv}{old}")
        L.append(f"  Итого: <b>{fmt.money(rows['amd'].sum(), 'AMD')}</b>")
        L.append("")
    by_cur = nz.groupby("currency").agg(eb=("eb", "sum"), amd=("amd", "sum"))
    if len(by_cur) > 1:
        L.append("По валютам: " + " · ".join(
            fmt.money(r.eb, cur) + ("" if cur == "AMD" else f" (≈ {fmt.mln(r.amd, 'AMD')})")
            for cur, r in by_cur.sort_values("amd", ascending=False).iterrows()))
    L.append(f"<b>Всего: {fmt.money(bal['total_amd'], 'AMD')}</b> ≈ {fmt.money(bal['total_rub'], 'RUB')}")
    amd = bal["fx"].get("AMD")
    tail = []
    if amd:
        tail.append(f"курс ЦБ: 100 ֏ = {fmt.num(amd * 100, 2)} ₽")
    if hidden:
        tail.append(f"счетов с нулём: {hidden} (есть в Excel)")
    if tail:
        L.append("<i>" + " · ".join(tail) + "</i>")
    png = None
    if len(nz) > 1:
        t = nz.assign(lab=[("Касса" if c_ else f"{b_.title()} ·{str(a_)[-4:]}") + ("" if cu == "AMD" else f" ({cu})")
                           for c_, b_, a_, cu in zip(nz["cash"], nz["bank"], nz["account"], nz["currency"])])
        t = t.sort_values("amd", ascending=False).head(12)
        png = charts.hbars(t["lab"], t["amd"], f"Деньги на {fmt.dday(bal['on'])}", "в драмах по курсу ЦБ",
                           shares=list(t["amd"] / bal["total_amd"] * 100) if bal["total_amd"] else None)

    def excel():
        return f"Армения_остатки_денег_{bal['on']:%Y-%m-%d}.xlsx", xl.book([_bank_sheet(bal)])
    return Reply("\n".join(L), [png] if png else [], excel)


# ── движение денег ─────────────────────────────────────────────────────────

def moves(code: str) -> Reply:
    a, b = periods.resolve(code, today_am() - timedelta(days=1))
    label = periods.label(code, a, b)
    m = fin.moves(a, b)
    if not m["n"]:
        return Reply(f"💸 За {esc(label)} операций по армянским компаниям нет.")
    it = m["items"]
    tiles = [dict(label="Поступило", value=fmt.mln(m["inflow"]).replace(" ֏", ""), tone="up", note="драм"),
             dict(label="Списано", value=fmt.mln(m["outflow"]).replace(" ֏", ""), tone="down", note="драм",
                  bar=charts.C["ret"]),
             dict(label="Сальдо", value=fmt.mln(m["inflow"] - m["outflow"]).replace(" ֏", ""), note="драм",
                  bar=charts.C["navy"])]
    card = charts.card(f"Движение денег · {label}", "по выпискам, в драмах", tiles)
    top = it.head(12)
    png = charts.hbars([_clean(i) for i in top["item"]], top["net"], "Сальдо по статьям CF", "драм") if len(top) else None
    inc = it[it["net"] > 0].sort_values("net", ascending=False).head(6)
    out = it[it["net"] < 0].sort_values("net").head(8)
    L = [f"💸 <b>Движение денег · {esc(label)}</b>"]
    if len(inc):
        L.append("<b>Поступления</b>")
        L.append(table([("", 22, "<"), ("тыс֏", 9, ">")], [[_clean(r.item), k(r.net)] for r in inc.itertuples()]))
    if len(out):
        L.append("<b>Расходы</b>")
        L.append(table([("", 22, "<"), ("тыс֏", 9, ">")], [[_clean(r.item), k(-r.net)] for r in out.itertuples()]))
    if m["unassigned"]:
        L.append(f"⚠️ Не разнесено по статьям: {m['unassigned']} операций")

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
                       ("dt", "Поступление", "money"), ("cr", "Списание", "money")], rows=ops_.sort_values("d")),
        ]))
    return Reply("\n".join(L), [b_ for b_ in (card, png) if b_], excel)


# ── займы ──────────────────────────────────────────────────────────────────

LOAN_COLS = [("owner", "Компания", "text"), ("loan_direction_label", "Направление", "text"),
             ("counterparty_name", "Контрагент", "text"), ("contract_number", "Договор", "text"),
             ("contract_date", "Дата договора", "date"), ("currency", "Валюта", "text"),
             ("amount", "Лимит по договору", "unit"), ("total_drawdown", "Получено / выдано", "unit"),
             ("rate_pct", "Ставка, %", "pct"), ("repayment_date", "Срок возврата", "date"),
             ("days_left", "Дней до возврата", "days"), ("total_repaid", "Возвращено тела", "unit"),
             ("ending_balance", "Остаток тела", "unit"), ("total_interest_accrued", "Начислено %", "unit"),
             ("total_interest_repaid", "Уплачено %", "unit"), ("interest_balance", "Долг по %", "unit"),
             ("total_debt", "Всего долг в валюте", "unit"), ("debt_amd", "Всего долг, ֏", "money"),
             ("debt_rub", "Всего долг, ₽", "money")]


def loans(show_closed: bool = False) -> Reply:
    df = fin.loans()
    if df.empty:
        return Reply("🤝 Займов по армянским компаниям в расчёте нет.\n\n"
                     "<i>Займ появится здесь, когда у договора займа есть условия и прошёл расчёт начислений.</i>")
    fx = fin.rates_on(date.today(), list(df["currency"].fillna("RUB")) + ["AMD"])
    df["debt_rub"] = [d * fx.get(c_ or "RUB", np.nan) for d, c_ in zip(df["total_debt"], df["currency"])]
    df["debt_amd"] = df["debt_rub"] / fx["AMD"] if fx.get("AMD") else np.nan
    act = df if show_closed else df[~df["closed"]]
    L = [f"🤝 <b>Займы · на {fmt.dday(date.today())}</b>",
         f"Действующих: <b>{int((~df['closed']).sum())}</b>" + (f", погашенных: {int(df['closed'].sum())}" if df["closed"].any() else ""), ""]
    for direction, title in (("borrowed", "📥 Мы должны"), ("issued", "📤 Нам должны"), ("unknown", "❔ Направление не определено")):
        part = act[act["loan_direction"] == direction]
        if part.empty:
            continue
        L.append(f"<b>{title}</b> — {len(part)} шт., всего ≈ <b>{fmt.mln(part['debt_amd'].sum(), 'AMD')}</b>")
        for cur_, pc in part.groupby("currency"):
            L.append(f"  в {cur_}: {fmt.money(pc['total_debt'].sum(), cur_)} (тело {fmt.money(pc['ending_balance'].sum(), cur_)}"
                     f" + % {fmt.money(pc['interest_balance'].sum(), cur_)})")
        for r in part.itertuples():
            due = "срок не указан"
            if pd.notna(r.repayment_date):
                dl = r.days_left
                due = f"вернуть до {r.repayment_date:%d.%m.%Y}" + (
                    f" ⚠️ просрочен на {-dl} дн." if dl < 0 and not r.closed else f" (через {dl} дн.)" if dl <= 60 and not r.closed else "")
            rate = f"{fmt.num(r.rate_pct, 2)}% годовых" if r.rate_pct else "без процентов"
            got = f"получено {fmt.money(r.total_drawdown, r.currency)}" if direction != "issued" else f"выдано {fmt.money(r.total_drawdown, r.currency)}"
            lim = f" из {fmt.money(r.amount, r.currency)} по договору" if r.amount and abs(r.amount - r.total_drawdown) > 0.5 else ""
            L.append(f"\n• <b>{esc(r.counterparty_name)}</b> · № {esc(r.contract_number or '—')}"
                     f"{f' от {r.contract_date:%d.%m.%Y}' if pd.notna(r.contract_date) else ''}")
            L.append(f"   {got}{lim}")
            L.append(f"   {rate} · {due}")
            L.append(f"   долг: тело <b>{fmt.money(r.ending_balance, r.currency)}</b> + % {fmt.money(r.interest_balance, r.currency)}"
                     + (" · погашен" if r.closed else ""))
        L.append("")
    soon = act[(act["days_left"].notna()) & (act["days_left"] <= 30) & (~act["closed"])]
    if len(soon):
        L.append(f"💡 В ближайшие 30 дней срок возврата: " + ", ".join(
            f"{esc(r.counterparty_name)} ({r.repayment_date:%d.%m})" for r in soon.itertuples()))

    def excel():
        return f"Армения_займы_{date.today():%Y-%m-%d}.xlsx", xl.book([dict(
            name="Займы", title="Займы армянских компаний",
            subtitle=f"на {date.today():%d.%m.%Y}; суммы в валюте договора, итог — в драмах и рублях по курсу ЦБ",
            cols=LOAN_COLS, rows=df)])
    return Reply("\n".join(L), [], excel)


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
    rows = []
    for r in m.iloc[::-1].itertuples():
        dp = getattr(r, "diff_pct", None)
        rows.append([f"{fmt.MONTHS[r.period.month - 1][:3]} {r.period:%y}", k(r.rev), p0(r.margin),
                     "—" if dp is None or pd.isna(dp) else ("0%" if abs(dp) < 0.3 else f"{dp:+.1f}%".replace(".", ","))])
    L = ["📒 <b>Продажи для мен пака</b> · файлы 1С, без НДС",
         table([("", 7, "<"), ("тыс֏", 8, ">"), ("марж", 4, ">"), ("к опер.", 7, ">")], rows),
         "<i>«к опер.» — расхождение с оперативными данными хранилища 1С за тот же месяц</i>"]
    g = m.assign(t=pd.to_datetime(m["period"]), cost_s=m["cost"].clip(lower=0),
                 profit_s=(m["rev"] + m["ret"] - m["cost"].clip(lower=0)).clip(lower=0))
    png = charts.pnl_frame(g.assign(cost=g["cost_s"], profit=g["profit_s"]), "month", "Продажи для мен пака",
                           "по файлам 1С, драм без НДС · себестоимость + валовая прибыль; ниже нуля — возвраты")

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
    return Reply("\n".join(L), [png], excel)


# ── итоги недели ───────────────────────────────────────────────────────────

def weekly(cur: str = "AMD") -> Reply:
    _, x, st, _ = frames(cur)
    full = last_full_day(cur)
    if full is None:
        return Reply("Нет данных продаж.")
    lt = pd.Timestamp(full)
    end = lt if lt.weekday() == 6 else lt - pd.Timedelta(days=lt.weekday() + 1)
    a, pa, pb = end - pd.Timedelta(days=6), end - pd.Timedelta(days=13), end - pd.Timedelta(days=7)
    w, wp = _cut(x, a, end), _cut(x, pa, pb)
    k_, kp = ops.kpis(w), ops.kpis(wp)
    if w.empty:
        return Reply("За прошлую неделю продаж нет.")

    def tone(v):
        return None if v is None else "flat" if abs(v) < 1 else "up" if v > 0 else "down"
    m = lambda v: fmt.mln(v, cur).replace(" ֏", "").replace(" ₽", "")  # noqa: E731
    dr, dc, da = fmt.ch(k_["rev"], kp["rev"]), fmt.ch(k_["checks"], kp["checks"]), fmt.ch(k_["avg_check"], kp["avg_check"])
    dm = (k_["margin"] - kp["margin"]) if k_.get("margin") is not None and kp.get("margin") is not None else None
    from . import plans as _pl
    _wp = _pl.week(_pl.DEFAULT, a.date())
    _ra = _cut(frames("AMD")[1], a, end)["rev"].sum()
    tiles = [dict(label="Выручка за неделю", value=m(k_["rev"]),
                  note=(f"{_ra / _wp * 100:.0f}% плана · {fmt.delta(dr)} к прошлой" if _wp else f"{fmt.delta(dr)} к прошлой неделе"),
                  tone=tone((_ra / _wp * 100 - 100) if _wp else dr)),
             dict(label="Валовая прибыль", value=m(k_["profit"]), note=f"маржа {p0(k_['margin'])}" +
                  (f" ({fmt.pp(dm)})" if dm is not None else ""), tone=tone(dm)),
             dict(label="Чеков · средний чек", value=f"{fmt.num(k_['checks'])} · {m(k_['avg_check'])}",
                  note=f"чеков {fmt.delta(dc)}, чек {fmt.delta(da)}", tone=tone(dc))]
    card = charts.card(f"Итоги недели {a:%d.%m}–{end:%d.%m}", f"в {'драмах' if cur == 'AMD' else 'рублях'} без НДС · "
                       f"сравнение с {pa:%d.%m}–{pb:%d.%m}", tiles)
    cd = w.groupby(w["d"].dt.weekday)["rev"].sum().reindex(range(7), fill_value=0)
    pd_ = wp.groupby(wp["d"].dt.weekday)["rev"].sum().reindex(range(7), fill_value=0)
    comp = charts.compare([d.capitalize() for d in fmt.WD], cd.values, pd_.values, ["эта неделя", "прошлая"],
                          "Выручка по дням недели", f"без НДС, {U[cur]}")
    g = ops.grouped(w, ["brand"])
    g = g[g["brand"] != ""].head(8)
    prev = ops.grouped(wp, ["brand"]).set_index("brand")["rev"]
    br = charts.hbars(g["brand"], g["rev"], "Лидеры недели по брендам", f"выручка, {U[cur]} · доля; справа — маржа",
                      shares=list(g["share"]), margins=list(g["margin"])) if len(g) else None
    L = [f"🗓 <b>Итоги недели {a:%d.%m}–{end:%d.%m}</b>",
         f"Выручка <b>{fmt.mln(k_['rev'], cur)}</b> {fmt.delta(dr)} к прошлой неделе"]
    from . import plans
    wp_plan = plans.week(plans.DEFAULT, a.date())
    if wp_plan:
        rev_amd = _cut(frames("AMD")[1], a, end)["rev"].sum()
        gm_p = plans.week_gm(plans.DEFAULT, a.date())
        L.append(f"🎯 План недели {fmt.mln(wp_plan)}: выполнено <b>{rev_amd / wp_plan * 100:.0f}%</b>"
                 + (f", маржа {p0(k_['margin'])} при плане {gm_p:.0f}%" if gm_p else ""))
    best = cd.idxmax()
    L.append(f"Лучший день — {fmt.WD[best]} ({fmt.mln(cd.max(), cur)})")
    if len(g):
        L.append("🏆 " + ", ".join(f"{esc(r.brand)} {fmt.delta(fmt.ch(r.rev, prev.get(r.brand)))}".strip()
                                    for r in g.head(3).itertuples()))
    sl = ops.sellers(w)
    if not sl.empty:
        L.append("👤 Продавец недели: " + f"<b>{esc(sl.iloc[0]['seller'])}</b> — {fmt.mln(sl.iloc[0]['rev'], cur)}")
    low = _low_list(st, 5)
    if low:
        L += ["", "🔻 <b>Заканчивается</b>"] + [f"• {t}" for t in low]
    return Reply("\n".join(L), [b_ for b_ in (card, comp, br) if b_])


# ── список на дозаказ ──────────────────────────────────────────────────────

def order_days() -> int:
    from . import store
    try:
        return max(7, min(120, int(store.kv_get("order_days") or 30)))
    except ValueError:
        return 30


ORDER_COLS = [("store", "Магазин", "text"), ("brand", "Бренд", "text"), ("article", "Артикул", "text"),
              ("name", "Наименование", "text"), ("size", "Размер", "text"), ("on_hand", "Остаток, шт.", "qty"),
              ("sold_28", "Продано 28 дн.", "qty"), ("per_day", "В день, шт.", "rate"), ("cover", "Хватит, дн.", "days"),
              ("order", "Дозаказать, шт.", "qty"), ("cost_unit", "Себест. ед.", "unit"), ("order_cost", "Сумма по себест.", "money"),
              ("last_sale", "Последняя продажа", "date")]


def order_list(cur: str = "AMD") -> Reply:
    _, _, st, _ = frames(cur)
    days = order_days()
    g = st[(~st["pack"]) & (st["sold_28"] > 0)].copy()
    g["per_day"] = g["sold_28"] / 28.0
    g["need"] = g["per_day"] * days - g["on_hand"].clip(lower=0)
    g = g[(g["status"].isin(["low", "out"])) & (g["need"] >= 1)]
    if g.empty:
        return Reply("🧾 Дозаказывать нечего: ходового товара хватает больше чем на 14 дней.")
    g["order"] = np.ceil(g["need"])
    g["order_cost"] = g["order"] * g["cost_unit"].fillna(0)
    g = g.sort_values(["brand", "article", "size"])
    by_b = g.groupby("brand").agg(n=("order", "size"), qty=("order", "sum"), cost=("order_cost", "sum")) \
        .sort_values("cost", ascending=False)
    rows = [[_clean(b_) or "—", fmt.num(r.qty), k(r.cost)] for b_, r in by_b.head(12).iterrows()]
    L = [f"🧾 <b>Список на дозаказ</b> · запас на {days} дн.",
         f"Позиций (размеров): <b>{fmt.num(len(g))}</b>, штук: <b>{fmt.num(g['order'].sum())}</b>, "
         f"по себестоимости ≈ <b>{fmt.mln(g['order_cost'].sum(), cur)}</b>",
         table([("бренд", 16, "<"), ("шт.", 6, ">"), (f"тыс{S[cur]}", 9, ">")], rows),
         "<i>Считаю по продажам за 28 дней: сколько докупить, чтобы хватило на "
         f"{days} дн. Срок запаса меняется в «⚙️ Администрирование».</i>"]

    def excel():
        return (f"Армения_дозаказ_{today_am():%Y-%m-%d}.xlsx", xl.book([
            dict(name="Дозаказ", title="Список на дозаказ", subtitle=f"запас на {days} дн. по продажам за 28 дней, {S[cur]}",
                 cols=ORDER_COLS, rows=g),
            dict(name="По брендам", title="Дозаказ по брендам", subtitle=f"{S[cur]}",
                 cols=[("brand", "Бренд", "text"), ("n", "Позиций", "qty"), ("qty", "Штук", "qty"),
                       ("cost", "Сумма по себест.", "money")], rows=by_b.reset_index())]))
    return Reply("\n".join(L), [], excel)


# ── итоги месяца ───────────────────────────────────────────────────────────

def monthly(cur: str = "AMD", month: date | None = None) -> Reply:
    """Итоги прошлого месяца: к предыдущему месяцу, к тому же месяцу год назад, план, 13 месяцев на графике."""
    _, x, st, _ = frames(cur)
    full = last_full_day(cur)
    if full is None:
        return Reply("Нет данных продаж.")
    m0 = month or periods.add_months(full.replace(day=1), -1 if full.day < calendar.monthrange(full.year, full.month)[1] else 0)
    m1 = (pd.Timestamp(m0) + pd.offsets.MonthEnd(0)).date()
    pm0 = periods.add_months(m0, -1)
    pm1 = (pd.Timestamp(pm0) + pd.offsets.MonthEnd(0)).date()
    y0, y1 = periods.add_months(m0, -12), (pd.Timestamp(periods.add_months(m0, -12)) + pd.offsets.MonthEnd(0)).date()
    w, wp, wy = _cut(x, m0, m1), _cut(x, pm0, pm1), _cut(x, y0, y1)
    if w.empty:
        return Reply(f"За {fmt.MONTHS[m0.month - 1]} продаж нет.")
    k_, kp, ky = ops.kpis(w), ops.kpis(wp), ops.kpis(wy)

    def tone(v):
        return None if v is None else "flat" if abs(v) < 1 else "up" if v > 0 else "down"
    m = lambda v: fmt.mln(v, cur).replace(" ֏", "").replace(" ₽", "")  # noqa: E731
    name = f"{fmt.MONTHS[m0.month - 1]} {m0.year}"
    dr, dy = fmt.ch(k_["rev"], kp["rev"]), fmt.ch(k_["rev"], ky["rev"]) if not wy.empty else None
    dm = (k_["margin"] - kp["margin"]) if k_.get("margin") is not None and kp.get("margin") is not None else None
    plan = plan_of(m0)
    rev_amd = _cut(frames("AMD")[1], m0, m1)["rev"].sum()
    tiles = [dict(label=f"Выручка · {name}", value=m(k_["rev"]), note=f"{fmt.delta(dr)} к прошлому месяцу",
                  tone=tone(dr)),
             dict(label="К тому же месяцу год назад", value=fmt.delta(dy) if dy is not None else "—",
                  note=f"{fmt.MONTHS[y0.month - 1]} {y0.year}: {m(ky['rev'])}" if not wy.empty else "нет данных за год назад",
                  tone=tone(dy), bar=charts.C["navy"]),
             (dict(label="План", value=f"{rev_amd / plan * 100:.0f}%", note=f"из {fmt.mln(plan)}",
                   tone="up" if rev_amd >= plan else "down") if plan else
              dict(label="Валовая прибыль", value=m(k_["profit"]), note=fmt.delta(fmt.ch(k_["profit"], kp["profit"])),
                   tone=tone(fmt.ch(k_["profit"], kp["profit"])))),
             dict(label="Маржа", value=p0(k_["margin"]), note=fmt.pp(dm) if dm is not None else "", tone=tone(dm)),
             dict(label="Чеков · средний чек", value=f"{fmt.num(k_['checks'])} · {m(k_['avg_check'])}",
                  note=f"чеков {fmt.delta(fmt.ch(k_['checks'], kp['checks']))}"),
             dict(label="Скидка · возвраты", value=f"{p0(k_['disc_pct'])} · {p0(k_['ret_pct'])}")]
    card = charts.card(f"Итоги месяца · {name}", f"в {'драмах' if cur == 'AMD' else 'рублях'} без НДС", tiles)
    g = pnl_table(_cut(x, periods.add_months(m0, -12), m1), "month")
    chart = pnl_chart(g, "month", "Выручка по месяцам", cur)
    gb = ops.grouped(w, ["brand"])
    gb = gb[gb["brand"] != ""].head(8)
    br = charts.hbars(gb["brand"], gb["rev"], f"Бренды · {name}", f"выручка, {U[cur]} · доля; справа — маржа",
                      shares=list(gb["share"]), margins=list(gb["margin"])) if len(gb) else None
    L = [f"📆 <b>Итоги месяца · {name}</b>",
         f"Выручка <b>{fmt.mln(k_['rev'], cur)}</b> {fmt.delta(dr)} к прошлому месяцу"
         + (f", {fmt.delta(dy)} к тому же месяцу {y0.year} года" if dy is not None else "")]
    if plan:
        L.append(f"🎯 План {fmt.mln(plan)}: выполнено {rev_amd / plan * 100:.0f}%")
    rank = g.sort_values("rev", ascending=False).reset_index(drop=True)
    pos = rank.index[rank["t"] == pd.Timestamp(m0)]
    if len(pos) and len(rank) >= 6:
        L.append(f"Это {pos[0] + 1}-й результат из {len(rank)} последних месяцев")
    sl = ops.sellers(w)
    if not sl.empty:
        L.append(f"👤 Продавец месяца: <b>{esc(sl.iloc[0]['seller'])}</b> — {fmt.mln(sl.iloc[0]['rev'], cur)}")

    def excel():
        return (f"Армения_итоги_{m0:%Y-%m}.xlsx", xl.book([
            dict(name="По месяцам", title="Продажи по месяцам", subtitle=f"{S[cur]} без НДС", cols=PNL_COLS,
                 rows=_pnl_rows(g, "month")),
            _dim_sheet(w, "brand", name, cur), _dim_sheet(w, "tg", name, cur), _sellers_sheet(w, name, cur)]))
    return Reply("\n".join(L), [b_ for b_ in (card, chart, br) if b_], excel)


# ── товары без себестоимости ───────────────────────────────────────────────

NC_ART = [("article", "Артикул", "text"), ("name", "Наименование", "text"), ("name_orig", "Наименование в 1С", "text"),
          ("brand", "Бренд", "text"), ("tg", "TG", "text"), ("first", "Первая продажа", "date"),
          ("last", "Последняя продажа", "date"), ("months", "Месяцы продаж", "text"), ("qty", "Продано, шт.", "qty"),
          ("rev", "Выручка без НДС", "money"), ("on_hand", "Остаток сейчас, шт.", "qty")]
NC_MON = [("label", "Месяц", "text"), ("rev_all", "Выручка всего", "money"), ("rev", "Без себестоимости", "money"),
          ("share", "Доля, %", "pct"), ("arts", "Артикулов", "qty"), ("lines", "Строк чеков", "qty")]


def no_cost(cur: str = "AMD") -> Reply:
    """Продажи без себестоимости («Цена1» в 1С) за всю историю: по месяцам, по товарам, по чекам; и остаток."""
    _, x, st, _ = frames(cur)
    last = last_day(cur)
    if last is None:
        return Reply("Нет данных продаж.")
    miss = x[~x["cost_known"]]
    allm = x.groupby("month")["rev"].sum()
    mm = miss.groupby("month").agg(rev=("rev", "sum"), arts=("article", "nunique"), lines=("rev", "size"))
    mon = pd.DataFrame({"rev_all": allm}).join(mm).fillna({"rev": 0.0, "arts": 0, "lines": 0}).reset_index()
    mon["share"] = (mon["rev"] / mon["rev_all"] * 100).where(mon["rev_all"] != 0)
    mon["label"] = mon["month"].map(lambda t: f"{fmt.MONTHS[t.month - 1]} {t.year}")
    art = miss.groupby("article").agg(name=("name", "first"), name_orig=("name_orig", "first"), brand=("brand", "first"),
                                      tg=("tg", "first"), first=("d", "min"), last=("d", "max"), qty=("q", "sum"),
                                      rev=("rev", "sum"))
    months = miss.groupby("article")["month"].apply(
        lambda s_: ", ".join(f"{fmt.MONTHS[t.month - 1][:3]} {t:%y}" for t in sorted(s_.unique())))
    art["months"] = months
    oh = st[st["cost_unit"].isna() & (st["on_hand"] > 0) & (~st["pack"])]
    ohg = oh.groupby("article").agg(name=("name", "first"), name_orig=("name_orig", "first"), brand=("brand", "first"),
                                    tg=("tg", "first"), on_hand=("on_hand", "sum"))
    art = art.join(ohg[["on_hand"]], how="left").reset_index().sort_values("rev", ascending=False)
    share = miss["rev"].sum() / x["rev"].sum() * 100 if x["rev"].sum() else 0
    rows = [[f"{fmt.MONTHS[r.month.month - 1][:3]} {r.month:%y}", k(r.rev), f"{r.share:.1f}%".replace(".", ","),
             fmt.num(r.arts)] for r in mon.itertuples() if r.rev_all]
    L = ["❓ <b>Продажи без себестоимости</b> (нет «Цена1» в 1С) · вся история",
         f"Всего: <b>{fmt.num(len(art))}</b> артикулов на {fmt.mln(miss['rev'].sum(), cur)} — "
         f"{fmt.num(share, 1)}% выручки с {x['d'].min():%d.%m.%Y}",
         table([("месяц", 7, "<"), (f"тыс{S[cur]}", 8, ">"), ("доля", 6, ">"), ("арт.", 5, ">")], rows),
         f"Сейчас в остатке без себестоимости: <b>{fmt.num(len(ohg))}</b> артикулов, {fmt.num(oh['on_hand'].sum())} шт.",
         "<i>По этим позициям себестоимость считается нулевой, маржа по ним завышена. В Excel — по месяцам, "
         "по товарам, все строки чеков и остаток; его можно отправить бухгалтерии.</i>"]
    png = None
    mp = mon[mon["rev_all"] > 0]
    if len(mp) > 1:
        png = charts.bars([f"{fmt.MONTHS[t.month - 1][:3]}\n{t:%y}" for t in mp["month"]], list(mp["share"].fillna(0)),
                          "Доля продаж без себестоимости", "% выручки без НДС по месяцам", highlight_last=False,
                          fmt=lambda v: f"{v:.1f}%".replace(".", ","))

    def excel():
        lines = miss.assign(day=miss["d"])
        return (f"Армения_без_себестоимости_{today_am():%Y-%m-%d}.xlsx", xl.book([
            dict(name="По месяцам", title="Продажи без себестоимости по месяцам",
                 subtitle=f"вся история с {x['d'].min():%d.%m.%Y} по {last:%d.%m.%Y}, {S[cur]} без НДС", cols=NC_MON,
                 rows=mon[mon["rev_all"] > 0], totals=False),
            dict(name="Товары", title="Товары, проданные без себестоимости (Цена1)",
                 subtitle=f"вся история, {S[cur]}; «Остаток сейчас» — если товар ещё лежит в магазине", cols=NC_ART,
                 rows=art),
            dict(name="Чеки", title="Строки чеков без себестоимости", subtitle=f"вся история, {S[cur]}",
                 cols=[("day", "Дата", "date"), ("doc_number", "Чек", "text"), ("store", "Магазин", "text"),
                       ("article", "Артикул", "text"), ("name", "Наименование", "text"), ("q", "Кол-во", "qty"),
                       ("rev", "Выручка без НДС", "money")], rows=lines.sort_values("d")),
            dict(name="Остаток без себестоимости", title="Остаток без себестоимости сейчас", subtitle="шт.",
                 cols=[("article", "Артикул", "text"), ("name", "Наименование", "text"),
                       ("name_orig", "Наименование в 1С", "text"), ("brand", "Бренд", "text"), ("tg", "TG", "text"),
                       ("on_hand", "Остаток, шт.", "qty")],
                 rows=ohg.reset_index().sort_values("on_hand", ascending=False)),
        ]))
    return Reply("\n".join(L), [png] if png else [], excel)


# ── планы: файл со всеми планами (он же шаблон для заполнения) ─────────────

def plans_xlsx(co: str = "am") -> tuple[str, bytes]:
    from . import plans
    _, x, _, _ = frames("AMD")
    today = today_am()
    start = plans.monday(periods.add_months(today.replace(day=1), -3))
    weeks = []
    for i in range(60):
        mon = start + timedelta(days=7 * i)
        end = mon + timedelta(days=6)
        p_ = plans.week(co, mon)
        fact = _cut(x, mon, end)["rev"].sum() if mon <= today else None
        weeks.append({"no": f"{mon.isocalendar()[1]:02d} / {mon.isocalendar()[0]}",
                      "rng": f"{mon:%d.%m.%Y} - {end:%d.%m.%Y}", "plan": p_, "gm": plans.week_gm(co, mon),
                      "fact": fact if fact else None,
                      "pct": (fact / p_ * 100) if fact and p_ else None})
    months = []
    for i in range(-3, 13):
        m0 = periods.add_months(today.replace(day=1), i)
        p_, src = plans.month(co, m0)
        m1 = (pd.Timestamp(m0) + pd.offsets.MonthEnd(0)).date()
        fact = _cut(x, m0, m1)["rev"].sum() if m0 <= today else None
        months.append({"m": f"{fmt.MONTHS[m0.month - 1]} {m0.year}", "plan": p_,
                       "src": {"месяц": "задан на месяц", "недели": "сумма недель"}.get(src, ""),
                       "fact": fact if fact else None, "pct": (fact / p_ * 100) if fact and p_ else None})
    name = plans.COMPANIES.get(co, co)
    return (f"Планы_{name}_{today:%Y-%m-%d}.xlsx", xl.book([
        dict(name="План по неделям", title=f"{name} · план продаж по неделям",
             subtitle="план недели: «Продажи без НДС» (драмы) и «% GM» (число, например 43); диапазон не меняйте; "
                      "факт и выполнение бот заполняет сам",
             cols=[("no", "Неделя", "text"), ("rng", "Диапазон", "text"), ("plan", "Продажи без НДС, ֏", "money"),
                   ("gm", "% GM", "pct"), ("fact", "Факт без НДС, ֏", "money"), ("pct", "Выполнение, %", "pct")],
             rows=weeks, totals=False),
        dict(name="План по месяцам", title=f"{name} · план продаж по месяцам",
             subtitle="«План без НДС» можно заполнить, если план есть только на месяц; пустой — считается из недель",
             cols=[("m", "Месяц", "text"), ("plan", "План без НДС, ֏", "money"), ("src", "Откуда план", "text"),
                   ("fact", "Факт без НДС, ֏", "money"), ("pct", "Выполнение, %", "pct")], rows=months, totals=False),
    ]))


# ── выполнение плана ───────────────────────────────────────────────────────

def plan_view() -> Reply:
    from . import plans
    co = plans.DEFAULT
    _, x, _, _ = frames("AMD")
    full = last_full_day("AMD")
    if full is None:
        return Reply("Нет данных продаж.")
    m0 = full.replace(day=1)
    plan_m, src = plans.month(co, m0)
    mon = plans.monday(full)
    wk = plans.week(co, full)
    if not plan_m and not wk:
        return Reply("🎯 Планы ещё не заданы. Администратор задаёт их в «⚙️ Администрирование» → «🎯 План продаж».")
    dim = calendar.monthrange(full.year, full.month)[1]
    mtd = _cut(x, m0, full)["rev"].sum()
    exp = plans.to_date(co, full) or 0
    tiles = []
    if plan_m:
        forecast = mtd / full.day * dim
        need = (plan_m - mtd) / (dim - full.day) if dim > full.day and plan_m > mtd else None
        tiles += [dict(label=f"Месяц: выполнено плана", value=f"{mtd / plan_m * 100:.0f}%",
                       note=f"{fmt.mln(mtd)} из {fmt.mln(plan_m)}", tone="up" if exp and mtd >= exp else "down"),
                  dict(label="К плану на сегодня", value=fmt.delta(fmt.ch(mtd, exp)) if exp else "—",
                       note=f"по плану к {full:%d.%m}: {fmt.mln(exp)}" if exp else "",
                       tone="up" if exp and mtd >= exp else "down", bar=charts.C["navy"]),
                  dict(label="Нужно в день до конца месяца", value=fmt.mln(need).replace(" ֏", "") if need else "✓",
                       note=f"прогноз {fmt.mln(forecast)}, {fmt.delta(fmt.ch(forecast, plan_m))} к плану",
                       tone="up" if forecast >= plan_m else "down", bar=charts.C["margin"])]
    if wk:
        wf = _cut(x, mon, full)["rev"].sum()
        wexp = wk * ((full - mon).days + 1) / 7
        gm_p = plans.week_gm(co, full)
        km = ops.kpis(_cut(x, mon, full))
        tiles += [dict(label=f"Неделя {mon:%d.%m}–{mon + timedelta(days=6):%d.%m}", value=f"{wf / wk * 100:.0f}%",
                       note=f"{fmt.mln(wf)} из {fmt.mln(wk)}", tone="up" if wf >= wexp else "down"),
                  dict(label="Неделя к плану на сегодня", value=fmt.delta(fmt.ch(wf, wexp)), note=f"по плану {fmt.mln(wexp)}",
                       tone="up" if wf >= wexp else "down", bar=charts.C["navy"]),
                  dict(label="Маржа недели · план", value=f"{p0(km['margin'])} · {gm_p:.0f}%" if gm_p else p0(km["margin"]),
                       tone=("up" if km.get("margin") and gm_p and km["margin"] >= gm_p else "down") if gm_p else None)]
    card = charts.card("Выполнение плана · Армения", f"выручка без НДС, драм · данные по {fmt.dday(full)}", tiles)
    pngs = [card]
    if plan_m:
        daily = _cut(x, m0, full).groupby("d")["rev"].sum()
        fact_cum, acc = [], 0.0
        for i in range(full.day):
            acc += daily.get(pd.Timestamp(m0 + timedelta(days=i)), 0.0)
            fact_cum.append(acc)
        plan_cum = [plans.to_date(co, m0 + timedelta(days=i)) or 0 for i in range(dim)]
        if not any(plan_cum):
            plan_cum = [plan_m * (i + 1) / dim for i in range(dim)]
        pngs.append(charts.burnup(range(dim), fact_cum, plan_cum, f"{fmt.MONTHS[m0.month - 1].capitalize()}: факт и план "
                                  "нарастающим итогом", "драм без НДС"))
    weeks = [mon - timedelta(days=7 * i) for i in range(7, -1, -1)]
    rows, labs, fv, pv = [], [], [], []
    for w0 in weeks:
        p_ = plans.week(co, w0)
        f_ = _cut(x, w0, min(w0 + timedelta(days=6), full))["rev"].sum()
        labs.append(f"{w0:%d.%m}")
        fv.append(f_)
        pv.append(p_ or 0)
        rows.append([f"{w0:%d.%m}", k(p_) if p_ else "—", k(f_), p0(f_ / p_ * 100) if p_ else "—"])
    if any(pv):
        pngs.append(charts.compare(labs, fv, pv, ["факт", "план"], "Недели: факт и план",
                                   "драм без НДС · последняя неделя — по сегодняшний день"))
    L = ["🎯 <b>Выполнение плана</b>", plan_line(full, mtd)]
    if any(pv):
        L.append(table([("неделя", 7, "<"), ("план", 7, ">"), ("факт", 7, ">"), ("вып.", 5, ">")], rows))
        L.append("<i>суммы в тыс. ֏ без НДС</i>")

    def excel():
        return plans_xlsx(co)
    return Reply("\n".join(t for t in L if t), pngs, excel)
