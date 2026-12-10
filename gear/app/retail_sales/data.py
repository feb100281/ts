# gear/app/retail_sales/data.py
"""Строки розничных продаж и возвратов (sales_retailsale) с курсом AMD→RUB на дату документа."""
from __future__ import annotations

import time
from datetime import date

import numpy as np
import pandas as pd

from .config import CACHE_SECONDS

_cache: dict = {"at": 0.0, "sig": None, "df": None}
SIG_EVERY = 20          # секунд между проверками, не появились ли новые строки

SQL = """
WITH fx AS (
    SELECT date::DATE AS d, CAST(rate AS DOUBLE) AS rate
    FROM pg.public.macro_currencyrate
    WHERE currency = 'AMD' AND base_currency = 'RUB'
),
s AS (
    SELECT r.id, r.owner_id, o.name AS company, r.kind,
           r.doc_date AS ts, r.doc_date::DATE AS d,
           r.doc_number, r.article_invoice, r.article, r.size, r.name,
           CAST(r.qty AS DOUBLE) AS qty, CAST(r.amount AS DOUBLE) AS amount,
           CAST(r.amount_novat AS DOUBLE) AS amount_novat, CAST(r.cost_total AS DOUBLE) AS cost,
           CAST(COALESCE(r.disc_manual_sum, 0) + COALESCE(r.disc_auto_sum, 0)
                + COALESCE(r.bonus_sum, 0) AS DOUBLE) AS discount
    FROM pg.public.sales_retailsale r
    JOIN pg.public.corporate_owners o ON o.id = r.owner_id
)
SELECT s.*, COALESCE(fx.rate, 0) AS rate
FROM s ASOF LEFT JOIN fx ON s.d >= fx.d
"""


def _signature():
    """Число строк и последний id — дёшево, через Django; меняется при каждой загрузке файла."""
    from django.db import connection
    with connection.cursor() as c:
        c.execute("SELECT count(*), COALESCE(max(id), 0) FROM sales_retailsale")
        return tuple(c.fetchone())


def load(force: bool = False) -> pd.DataFrame:
    """Все строки в памяти процесса; перечитываются, только если в базе что-то изменилось."""
    now = time.time()
    if not force and _cache["df"] is not None and now - _cache["at"] < SIG_EVERY:
        return _cache["df"]
    sig = _signature()
    if not force and _cache["df"] is not None and sig == _cache["sig"]:
        _cache["at"] = now
        return _cache["df"]
    from conns import get_duckdb_conn_with_opt
    with get_duckdb_conn_with_opt() as con:
        df = con.execute(SQL).df()
    _cache.update(at=now, sig=sig, df=_enrich(df))
    return _cache["df"]


def _enrich(df: pd.DataFrame) -> pd.DataFrame:
    """Один раз при загрузке: знаковые суммы в AMD, даты, часы — чтобы фильтры не считали это заново."""
    from django.conf import settings
    if df.empty:
        df = pd.DataFrame(columns=["id", "owner_id", "company", "kind", "ts", "d", "doc_number",
                                   "article_invoice", "article", "size", "name", "qty", "amount",
                                   "amount_novat", "cost", "discount", "rate"])
    # время 1С записано как местное в часовом поясе проекта (TIME_ZONE) — возвращаем «настенное» время
    df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(settings.TIME_ZONE).dt.tz_localize(None)
    df["d"] = df["ts"].dt.normalize()
    df["month"] = df["d"].dt.to_period("M").dt.to_timestamp()
    df["week"] = df["d"] - pd.to_timedelta(df["d"].dt.weekday, unit="D")      # понедельник недели
    df["wd"] = df["d"].dt.weekday
    df["hour"] = df["ts"].dt.hour
    for c in ("article_invoice", "article", "size", "name", "doc_number"):
        df[c] = df[c].fillna("").astype(str)
    sale = df["kind"].eq("sale")
    sign = np.where(sale, 1.0, -1.0)
    df["is_sale"] = sale
    df["a_sale"] = np.where(sale, df["amount_novat"], 0.0)
    df["a_ret"] = np.where(sale, 0.0, df["amount_novat"])
    df["a_gross"] = df["amount"] * sign
    df["a_cogs"] = df["cost"] * sign
    df["a_disc"] = np.where(sale, df["discount"], 0.0)
    df["qty_sale"] = np.where(sale, df["qty"], 0.0)
    df["qty_ret"] = np.where(sale, 0.0, df["qty"])
    df["rate"] = df["rate"].astype(float)
    return df.sort_values("d", kind="stable").reset_index(drop=True)


def bounds(df: pd.DataFrame) -> tuple[date | None, date | None]:
    if df.empty:
        return None, None
    return df["d"].min().date(), df["d"].max().date()


def prepare(df: pd.DataFrame, company, d_from, d_to, currency: str) -> pd.DataFrame:
    """Срез по компании и датам; деньги в выбранной валюте (RUB — по курсу на дату чека)."""
    mask = np.ones(len(df), dtype=bool)
    if company:
        mask &= (df["owner_id"] == int(company)).to_numpy()
    if d_from:
        mask &= (df["d"] >= pd.Timestamp(d_from)).to_numpy()
    if d_to:
        mask &= (df["d"] <= pd.Timestamp(d_to)).to_numpy()
    x = df.loc[mask]
    k = 1.0 if currency == "AMD" else x["rate"].to_numpy()
    return x.assign(rev_sale=x["a_sale"] * k, rev_ret=x["a_ret"] * k, gross=x["a_gross"] * k,
                    cogs=x["a_cogs"] * k, disc=x["a_disc"] * k,
                    rev=(x["a_sale"] - x["a_ret"]) * k,
                    profit=(x["a_sale"] - x["a_ret"] - x["a_cogs"]) * k)


_names: dict = {"at": 0.0, "map": {}}


def names_ru() -> dict:
    """Наименование → по-русски (справочник переводов), обновляется раз в SIG_EVERY секунд."""
    now = time.time()
    if now - _names["at"] >= SIG_EVERY:
        from sales.models import RetailSaleName
        _names.update(at=now, map={n: r for n, r in
                                   RetailSaleName.objects.exclude(name_ru="").values_list("name", "name_ru")})
    return _names["map"]


def with_lang(x: pd.DataFrame, lang: str | None) -> pd.DataFrame:
    """Наименования на выбранном языке; без перевода остаётся оригинал."""
    if lang != "ru" or x.empty:
        return x
    m = names_ru()
    return x.assign(name=x["name"].map(m).fillna(x["name"])) if m else x


def kpis(x: pd.DataFrame) -> dict:
    s = x[x["is_sale"]]
    checks = s["doc_number"].nunique()
    rev = x["rev"].sum()
    sale = x["rev_sale"].sum()
    gross_sale = s["gross"].sum()
    return {
        "rev": rev, "sale": sale, "ret": x["rev_ret"].sum(),
        "rev_vat": x["gross"].sum(), "vat": x["gross"].sum() - rev,
        "ret_pct": x["rev_ret"].sum() / sale * 100 if sale else None,
        "cogs": x["cogs"].sum(), "profit": x["profit"].sum(),
        "margin": x["profit"].sum() / rev * 100 if rev else None,
        "checks": checks, "avg_check": gross_sale / checks if checks else None,
        "qty": x["qty_sale"].sum() - x["qty_ret"].sum(),
        "upt": s["qty"].sum() / checks if checks else None,
        "disc": x["disc"].sum(),
        "disc_pct": x["disc"].sum() / (gross_sale + x["disc"].sum()) * 100 if gross_sale else None,
    }


def by_month(x: pd.DataFrame) -> pd.DataFrame:
    g = x.groupby("month").agg(sale=("rev_sale", "sum"), ret=("rev_ret", "sum"), rev=("rev", "sum"),
                               rev_vat=("gross", "sum"),
                               cogs=("cogs", "sum"), profit=("profit", "sum"),
                               qty=("qty_sale", "sum"), qty_ret=("qty_ret", "sum"))
    g["checks"] = x.loc[x["is_sale"]].groupby("month")["doc_number"].nunique()
    g = g.reset_index()
    g["vat"] = g["rev_vat"] - g["rev"]
    g["checks"] = g["checks"].fillna(0)
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] != 0)
    g["ret_pct"] = (g["ret"] / g["sale"] * 100).where(g["sale"] != 0)
    return g


def week_label(week: pd.Series) -> tuple[list[str], list[str]]:
    """«02.11 – 08.11.2026» и «45 нед. 2026» для понедельников недель."""
    iso = week.dt.isocalendar()
    labels = [f"{a:%d.%m} – {a + pd.Timedelta(days=6):%d.%m.%Y}" for a in week]
    numbers = [f"{w} нед. {y}" for w, y in zip(iso["week"], iso["year"])]
    return labels, numbers


def by_week(x: pd.DataFrame) -> pd.DataFrame:
    """По неделям (пн–вс): выручка, маржа, чеки, средний чек и прирост к прошлой неделе."""
    g = x.groupby("week").agg(rev=("rev", "sum"), rev_vat=("gross", "sum"), profit=("profit", "sum"),
                              sale=("rev_sale", "sum"), ret=("rev_ret", "sum"), cogs=("cogs", "sum"),
                              qty=("qty_sale", "sum"), qty_ret=("qty_ret", "sum"),
                              days=("d", "nunique"))
    s = x.loc[x["is_sale"]]
    g["checks"] = s.groupby("week")["doc_number"].nunique()
    g["gross_sale"] = s.groupby("week")["gross"].sum()
    g = g.reset_index().fillna({"checks": 0, "gross_sale": 0.0})
    g["vat"] = g["rev_vat"] - g["rev"]
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] != 0)
    g["avg_check"] = (g["gross_sale"] / g["checks"]).where(g["checks"] != 0)
    # неделя полная, если в периоде все её 7 дней; прирост — только между полными неделями
    lo, hi = x["d"].min(), x["d"].max()
    g["full"] = (g["week"] >= lo) & (g["week"] + pd.Timedelta(days=6) <= hi)
    prev_full = g["full"].shift(1, fill_value=False)
    g["wow"] = (g["rev"].pct_change() * 100).where(g["full"] & prev_full)
    g["week_label"], g["week_no"] = week_label(g["week"])
    return g


def by_day(x: pd.DataFrame) -> pd.DataFrame:
    g = x.groupby("d").agg(rev=("rev", "sum"), profit=("profit", "sum")).reset_index()
    if g.empty:
        return g
    full = pd.DataFrame({"d": pd.date_range(g["d"].min(), g["d"].max(), freq="D")})
    g = full.merge(g, on="d", how="left").fillna(0.0)
    g["ma7"] = g["rev"].rolling(7, min_periods=1).mean()
    return g


def heat(x: pd.DataFrame) -> pd.DataFrame:
    """Выручка по дням недели и часам: среднее за один такой день."""
    s = x.loc[x["is_sale"]]
    if s.empty:
        return pd.DataFrame()
    days = s.groupby("wd")["d"].nunique()
    p = s.pivot_table(index="wd", columns="hour", values="rev", aggfunc="sum", fill_value=0.0)
    return p.div(days, axis=0)


GROUP_KEYS = {
    "model": ["article_invoice"],
    "sku": ["article", "size"],
    "check": ["doc_number", "d"],
    "day": ["d"],
    "week": ["week"],
    "month": ["month"],
}


def grouped(x: pd.DataFrame, level: str) -> pd.DataFrame:
    keys = GROUP_KEYS.get(level, GROUP_KEYS["model"])
    agg = dict(
        name=("name", "first"),
        qty=("qty_sale", "sum"), qty_ret=("qty_ret", "sum"),
        sale=("rev_sale", "sum"), ret=("rev_ret", "sum"), rev=("rev", "sum"), rev_vat=("gross", "sum"),
        cogs=("cogs", "sum"), profit=("profit", "sum"), disc=("disc", "sum"),
        checks=("doc_number", "nunique"), last=("d", "max"),
    )
    if level in ("check", "day", "week", "month"):
        agg.pop("name")
    if "d" in keys:
        agg.pop("last")
    g = x.groupby(keys, sort=False, observed=True).agg(**agg).reset_index()
    if level == "week":
        g["week_label"], g["week_no"] = week_label(g["week"])
    total = g["rev"].sum()
    g["vat"] = g["rev_vat"] - g["rev"]
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] != 0)
    g["share"] = (g["rev"] / total * 100) if total else 0.0
    g["ret_pct"] = (g["ret"] / g["sale"] * 100).where(g["sale"] != 0)
    if level in ("day", "week", "month"):                 # время — по порядку, остальное — по выручке
        return g.sort_values(keys[0])
    return g.sort_values("rev", ascending=False)
