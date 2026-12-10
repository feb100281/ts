# gear/app/retail_sales/data.py
"""Строки розничных продаж и возвратов (sales_retailsale) с курсом AMD→RUB на дату документа."""
from __future__ import annotations

import time
from datetime import date

import pandas as pd

from .config import CACHE_SECONDS

_cache: dict = {"at": 0.0, "df": None}

SQL = """
WITH fx AS (
    SELECT date::DATE AS d, CAST(rate AS DOUBLE) AS rate
    FROM pg.public.macro_currencyrate
    WHERE currency = 'AMD' AND base_currency = 'RUB'
),
s AS (
    SELECT r.id, r.owner_id, o.name AS company, r.kind,
           r.doc_date AS ts, r.doc_date::DATE AS d, r.period::DATE AS period,
           r.doc_number, r.article_invoice, r.article, r.size, r.barcode, r.name,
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


def load(force: bool = False) -> pd.DataFrame:
    """Все строки; кэш на несколько минут, чтобы фильтры работали без запросов к базе."""
    if not force and _cache["df"] is not None and time.time() - _cache["at"] < CACHE_SECONDS:
        return _cache["df"]
    from conns import get_duckdb_conn_with_opt
    with get_duckdb_conn_with_opt() as con:
        df = con.execute(SQL).df()
    if df.empty:
        df = pd.DataFrame(columns=["id", "owner_id", "company", "kind", "ts", "d", "period", "doc_number",
                                   "article_invoice", "article", "size", "barcode", "name", "qty", "amount",
                                   "amount_novat", "cost", "discount", "rate"])
    # время 1С записано как местное в часовом поясе проекта (TIME_ZONE) — возвращаем «настенное» время
    from django.conf import settings
    df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(settings.TIME_ZONE).dt.tz_localize(None)
    df["d"] = df["ts"].dt.normalize()
    df["period"] = pd.to_datetime(df["period"])
    for c in ("article_invoice", "article", "size", "barcode", "name", "doc_number"):
        df[c] = df[c].fillna("").astype(str)
    _cache.update(at=time.time(), df=df)
    return df


def bounds(df: pd.DataFrame) -> tuple[date | None, date | None]:
    if df.empty:
        return None, None
    return df["d"].min().date(), df["d"].max().date()


def prepare(df: pd.DataFrame, company, d_from, d_to, currency: str) -> pd.DataFrame:
    """Фильтр и знаковые суммы: продажи «+», возвраты «−»; деньги в выбранной валюте."""
    x = df
    if company:
        x = x[x["owner_id"] == int(company)]
    if d_from:
        x = x[x["d"] >= pd.Timestamp(d_from)]
    if d_to:
        x = x[x["d"] <= pd.Timestamp(d_to)]
    x = x.copy()
    k = 1.0 if currency == "AMD" else x["rate"]
    sale = x["kind"].eq("sale")
    sign = sale.map({True: 1.0, False: -1.0})
    x["rev_sale"] = x["amount_novat"].where(sale, 0.0) * k
    x["rev_ret"] = x["amount_novat"].where(~sale, 0.0) * k
    x["rev"] = x["rev_sale"] - x["rev_ret"]
    x["gross"] = x["amount"] * sign * k
    x["cogs"] = x["cost"] * sign * k
    x["profit"] = x["rev"] - x["cogs"]
    x["disc"] = x["discount"].where(sale, 0.0) * k
    x["qty_sale"] = x["qty"].where(sale, 0.0)
    x["qty_ret"] = x["qty"].where(~sale, 0.0)
    x["is_sale"] = sale
    return x


def kpis(x: pd.DataFrame) -> dict:
    s = x[x["is_sale"]]
    checks = s["doc_number"].nunique()
    rev = x["rev"].sum()
    sale = x["rev_sale"].sum()
    gross_sale = s["gross"].sum()
    return {
        "rev": rev, "sale": sale, "ret": x["rev_ret"].sum(),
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
    g = x.groupby(x["d"].dt.to_period("M")).agg(
        sale=("rev_sale", "sum"), ret=("rev_ret", "sum"), rev=("rev", "sum"),
        cogs=("cogs", "sum"), profit=("profit", "sum"),
        checks=("doc_number", lambda s: s[x.loc[s.index, "is_sale"]].nunique()),
        qty=("qty_sale", "sum"), qty_ret=("qty_ret", "sum"),
    ).reset_index()
    g["month"] = g["d"].dt.to_timestamp()
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] != 0)
    g["ret_pct"] = (g["ret"] / g["sale"] * 100).where(g["sale"] != 0)
    return g.drop(columns="d")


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
    s = x[x["is_sale"]]
    if s.empty:
        return pd.DataFrame()
    days = s.groupby(s["d"].dt.weekday)["d"].nunique()
    p = s.pivot_table(index=s["d"].dt.weekday, columns=s["ts"].dt.hour, values="rev",
                      aggfunc="sum", fill_value=0.0)
    return p.div(days, axis=0)


GROUP_KEYS = {
    "model": ["article_invoice"],
    "sku": ["article", "size"],
    "check": ["doc_number", "d"],
    "day": ["d"],
    "month": ["month"],
}


def grouped(x: pd.DataFrame, level: str) -> pd.DataFrame:
    x = x.assign(month=x["d"].dt.to_period("M").dt.to_timestamp())
    keys = GROUP_KEYS.get(level, GROUP_KEYS["model"])
    agg = dict(
        name=("name", lambda s: s.mode().iat[0] if len(s) else ""),
        qty=("qty_sale", "sum"), qty_ret=("qty_ret", "sum"),
        sale=("rev_sale", "sum"), ret=("rev_ret", "sum"), rev=("rev", "sum"),
        cogs=("cogs", "sum"), profit=("profit", "sum"), disc=("disc", "sum"),
        checks=("doc_number", "nunique"), last=("d", "max"),
    )
    if level in ("check", "day", "month"):
        agg.pop("name")
    if "d" in keys:
        agg.pop("last")
    g = x.groupby(keys, dropna=False).agg(**agg).reset_index()
    total = g["rev"].sum()
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] != 0)
    g["share"] = (g["rev"] / total * 100) if total else 0.0
    g["ret_pct"] = (g["ret"] / g["sale"] * 100).where(g["sale"] != 0)
    g["avg_price"] = (g["sale"] / g["qty"]).where(g["qty"] != 0)
    return g.sort_values("rev", ascending=False)
