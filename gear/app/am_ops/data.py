# gear/app/am_ops/data.py
"""Оперативные продажи Армении из витрин am_dwh (модели managed=False в sales.models)."""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

from .config import DEAD_DAYS, DIMS, LOW_DAYS, SIG_EVERY, VAT

DIM_COLS = [d for d, _ in DIMS]
_cache: dict = {"at": 0.0, "sig": None, "sales": None, "stock": None, "pay": None, "sync": None}

SALE_COLS = ["kind", "doc_number", "ts", "store", "article", "size", "name", *DIM_COLS, "qty", "gross",
             "amount", "disc_auto", "disc_manual", "bonus_spent", "cost", "seller", "customer_id", "loyal",
             "rate_rub"]
STOCK_COLS = ["store", "store_type", "article", "size", "name", *DIM_COLS, "on_hand", "reserved", "since",
              "sold_28", "sold_90", "rev_90", "last_sale", "retail_price", "cost_unit", "rate_rub", "sales_to"]
PAY_COLS = ["d", "store", "method", "method_name", "amount", "checks", "rate_rub"]


NUMERIC = {"qty", "gross", "amount", "disc_auto", "disc_manual", "bonus_spent", "cost", "rate_rub", "on_hand",
           "reserved", "sold_28", "sold_90", "rev_90", "retail_price", "cost_unit", "checks"}


def _frame(model, cols) -> pd.DataFrame:
    """Витрина целиком одним запросом: числа сразу float8 — без Decimal на каждую ячейку."""
    from django.db import connection
    sel = ", ".join(f"{c}::float8 AS {c}" if c in NUMERIC else f"{c}::text AS {c}" if c == "customer_id" else c
                    for c in cols)
    try:
        with connection.cursor() as cur:
            cur.execute(f"SELECT {sel} FROM {connection.ops.quote_name(model._meta.db_table)}")
            return pd.DataFrame(cur.fetchall(), columns=cols)
    except Exception:                      # витрины ещё не созданы (до первой загрузки)
        return pd.DataFrame(columns=cols)


def warm():
    """Загрузка витрин в память сразу при старте процесса, чтобы первый пользователь не ждал."""
    import sys
    import threading
    if not any(k in " ".join(sys.argv) for k in ("gunicorn", "runserver", "uvicorn")):
        return                             # manage.py-команды и загрузка витрин прогрев не делают

    def _run():
        try:
            load()
        except Exception:
            pass
        finally:
            from django.db import connection
            connection.close()
    threading.Thread(target=_run, daemon=True).start()


def sync_info() -> dict | None:
    from sales.models import AmDwhSync
    try:
        last = AmDwhSync.objects.filter(ok=True).order_by("-id").values(
            "id", "finished_at", "last_package", "data_to", "mode").first()
        err = AmDwhSync.objects.order_by("-id").values("id", "ok", "message", "finished_at").first()
    except Exception:
        return None
    if last is None and err is None:
        return None
    return {"last": last, "latest": err}


def _num(df: pd.DataFrame, cols) -> None:
    for c in cols:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)


def _enrich_sales(df: pd.DataFrame) -> pd.DataFrame:
    _num(df, ["qty", "gross", "amount", "disc_auto", "disc_manual", "bonus_spent", "cost", "rate_rub"])
    ts = pd.to_datetime(df["ts"], format="mixed")
    if getattr(ts.dt, "tz", None) is not None:     # время чека — местное, без пояса
        ts = ts.dt.tz_convert("UTC").dt.tz_localize(None)
    df["ts"] = ts
    df["d"] = df["ts"].dt.normalize()
    df["month"] = df["d"].dt.to_period("M").dt.to_timestamp()
    df["week"] = df["d"] - pd.to_timedelta(df["d"].dt.weekday, unit="D")
    df["wd"] = df["d"].dt.weekday
    df["hour"] = df["ts"].dt.hour
    for c in ["store", "article", "size", "name", "seller", "doc_number", *DIM_COLS]:
        df[c] = df[c].fillna("").astype(str).str.strip()
    df["loyal"] = df["loyal"].astype(str).str.lower().isin(["true", "t", "1"])
    df["customer_id"] = df["customer_id"].astype(str).where(df["customer_id"].notna(), "")
    df["rate_rub"] = df.sort_values("ts")["rate_rub"].ffill().bfill()
    sale = df["kind"].eq("sale").to_numpy()
    sign = np.where(sale, 1.0, -1.0)
    net = df["amount"].to_numpy() / (1 + VAT)
    df["is_sale"] = sale
    df["a_rev"] = net * sign                                   # выручка без НДС, возвраты с минусом
    df["a_sale"] = np.where(sale, net, 0.0)
    df["a_ret"] = np.where(sale, 0.0, net)
    df["a_gross"] = df["amount"].to_numpy() * sign             # с НДС
    df["a_list"] = np.where(sale, df["gross"].fillna(df["amount"]).to_numpy(), 0.0)   # по цене до скидок
    df["a_cogs"] = df["cost"].fillna(0.0).to_numpy() * sign
    df["cost_known"] = df["cost"].notna().to_numpy()
    df["a_disc"] = np.where(sale, (df["disc_auto"] + df["disc_manual"]).to_numpy(), 0.0)
    df["a_disc_man"] = np.where(sale, df["disc_manual"].to_numpy(), 0.0)
    df["a_bonus"] = np.where(sale, df["bonus_spent"].to_numpy(), 0.0)
    df["q"] = df["qty"].to_numpy() * sign
    df["q_sale"] = np.where(sale, df["qty"].to_numpy(), 0.0)
    df["q_ret"] = np.where(sale, 0.0, df["qty"].to_numpy())
    return df.sort_values("ts", kind="stable").reset_index(drop=True)


def _enrich_stock(df: pd.DataFrame) -> pd.DataFrame:
    _num(df, ["on_hand", "reserved", "sold_28", "sold_90", "rev_90", "retail_price", "cost_unit", "rate_rub"])
    for c in ["store", "article", "size", "name", *DIM_COLS]:
        df[c] = df[c].fillna("").astype(str).str.strip()
    for c in ("since", "last_sale", "sales_to"):
        df[c] = pd.to_datetime(df[c])
    df["rate_rub"] = df["rate_rub"].ffill().bfill()
    daily = df["sold_28"] / 28.0
    df["cover"] = np.where(daily > 0, df["on_hand"] / daily.where(daily > 0, 1), np.nan)
    ref = df["sales_to"].max() if df["sales_to"].notna().any() else pd.Timestamp.today().normalize()
    df["nosale_days"] = (ref - df["last_sale"]).dt.days        # пусто — ни одной продажи за всю историю
    df["quiet_days"] = (ref - df["since"]).dt.days             # сколько дней не менялся остаток
    df["status"] = stock_status(df["on_hand"], df["sold_28"], df["sold_90"], df["cover"].fillna(np.inf))
    return df


def _signature():
    info = sync_info()
    return info["last"]["id"] if info and info["last"] else None


def load(force: bool = False) -> dict:
    """Витрины в памяти процесса; перечитываются только после новой загрузки из хранилища."""
    from sales.models import AmDwhPayment, AmDwhSale, AmDwhStock
    now = time.time()
    if not force and _cache["sales"] is not None and now - _cache["at"] < SIG_EVERY:
        return _cache
    sig = _signature()
    if not force and _cache["sales"] is not None and sig == _cache["sig"]:
        _cache["at"] = now
        return _cache
    sales = _enrich_sales(_frame(AmDwhSale, SALE_COLS))
    stock = _enrich_stock(_frame(AmDwhStock, STOCK_COLS))
    pay = _frame(AmDwhPayment, PAY_COLS)
    _num(pay, ["amount", "checks", "rate_rub"])
    pay["d"] = pd.to_datetime(pay["d"])
    pay["rate_rub"] = pay.sort_values("d")["rate_rub"].ffill().bfill()
    _cache.update(at=now, sig=sig, sales=sales, stock=stock, pay=pay, sync=sync_info())
    return _cache


def bounds(df: pd.DataFrame):
    if df.empty:
        return None, None
    return df["d"].min().date(), df["d"].max().date()


def options(df: pd.DataFrame, col: str) -> list[dict]:
    if df.empty or col not in df:
        return []
    vals = sorted(v for v in df[col].unique() if v)
    return [{"value": v, "label": v} for v in vals]


def _mask(df: pd.DataFrame, stores, slicers: dict) -> np.ndarray:
    m = np.ones(len(df), dtype=bool)
    if stores:
        m &= df["store"].isin(stores).to_numpy()
    for col, vals in (slicers or {}).items():
        if vals:
            m &= df[col].isin(vals).to_numpy()
    return m


def prepare(df: pd.DataFrame, stores, slicers: dict, d1, d2, cur: str) -> pd.DataFrame:
    m = _mask(df, stores, slicers)
    if d1:
        m &= (df["d"] >= pd.Timestamp(d1)).to_numpy()
    if d2:
        m &= (df["d"] <= pd.Timestamp(d2)).to_numpy()
    x = df.loc[m]
    k = 1.0 if cur == "AMD" else x["rate_rub"].to_numpy()
    return x.assign(rev=x["a_rev"] * k, sale=x["a_sale"] * k, ret=x["a_ret"] * k, gross_vat=x["a_gross"] * k,
                    list_vat=x["a_list"] * k, cogs=x["a_cogs"] * k, disc=x["a_disc"] * k,
                    disc_man=x["a_disc_man"] * k, bonus=x["a_bonus"] * k,
                    profit=(x["a_rev"] - x["a_cogs"]) * k)


def prepare_stock(st: pd.DataFrame, stores, slicers: dict, cur: str) -> pd.DataFrame:
    x = st.loc[_mask(st, stores, slicers)]
    k = 1.0 if cur == "AMD" else x["rate_rub"].to_numpy()
    on = x["on_hand"].clip(lower=0)
    return x.assign(cost_unit=x["cost_unit"] * k, stock_cost=on * x["cost_unit"].fillna(0) * k,
                    stock_retail=on * x["retail_price"].fillna(0) * k,
                    rev_90c=x["rev_90"] / (1 + VAT) * k)


def prepare_pay(p: pd.DataFrame, stores, d1, d2, cur: str) -> pd.DataFrame:
    m = np.ones(len(p), dtype=bool)
    if stores:
        m &= p["store"].isin(stores).to_numpy()
    if d1:
        m &= (p["d"] >= pd.Timestamp(d1)).to_numpy()
    if d2:
        m &= (p["d"] <= pd.Timestamp(d2)).to_numpy()
    x = p.loc[m]
    k = 1.0 if cur == "AMD" else x["rate_rub"].to_numpy()
    return x.assign(amt=x["amount"] * k)


def prev_range(d1, d2):
    """Предыдущий период той же длины, сразу перед выбранным."""
    if not d1 or not d2:
        return None, None
    a, b = pd.Timestamp(d1), pd.Timestamp(d2)
    n = (b - a).days + 1
    return (a - pd.Timedelta(days=n)).date(), (a - pd.Timedelta(days=1)).date()


def kpis(x: pd.DataFrame) -> dict:
    s = x[x["is_sale"]]
    checks = s["doc_number"].nunique()
    rev, sale = x["rev"].sum(), x["sale"].sum()
    gross_sale = s["gross_vat"].sum()
    known = x["cost_known"].mean() * 100 if len(x) else None
    list_vat = s["list_vat"].sum()
    return {
        "rev": rev, "sale": sale, "ret": x["ret"].sum(), "profit": x["profit"].sum(), "cogs": x["cogs"].sum(),
        "margin": x["profit"].sum() / rev * 100 if rev else None,
        "checks": checks, "avg_check": gross_sale / checks if checks else None,
        "qty": x["q"].sum(), "upt": s["qty"].sum() / checks if checks else None,
        "disc": x["disc"].sum(), "disc_pct": x["disc"].sum() / list_vat * 100 if list_vat else None,
        "disc_man": x["disc_man"].sum(),
        "ret_pct": x["ret"].sum() / sale * 100 if sale else None, "cost_known": known,
        "bonus": x["bonus"].sum(),
    }


def delta(cur_v, prev_v):
    if cur_v is None or prev_v in (None, 0) or pd.isna(prev_v) or pd.isna(cur_v):
        return None
    return (cur_v - prev_v) / abs(prev_v) * 100


def by_day(x: pd.DataFrame) -> pd.DataFrame:
    g = x.groupby("d").agg(rev=("rev", "sum"), profit=("profit", "sum")).reset_index()
    if g.empty:
        return g
    full = pd.DataFrame({"d": pd.date_range(g["d"].min(), g["d"].max(), freq="D")})
    g = full.merge(g, on="d", how="left").fillna(0.0)
    g["ma7"] = g["rev"].rolling(7, min_periods=1).mean()
    return g


def by_week(x: pd.DataFrame) -> pd.DataFrame:
    g = x.groupby("week").agg(rev=("rev", "sum"), profit=("profit", "sum"), days=("d", "nunique"))
    s = x.loc[x["is_sale"]]
    g["checks"] = s.groupby("week")["doc_number"].nunique()
    g["gross_sale"] = s.groupby("week")["gross_vat"].sum()
    g = g.reset_index().fillna({"checks": 0, "gross_sale": 0.0})
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] != 0)
    g["avg_check"] = (g["gross_sale"] / g["checks"]).where(g["checks"] != 0)
    lo, hi = x["d"].min(), x["d"].max()
    g["full"] = (g["week"] >= lo) & (g["week"] + pd.Timedelta(days=6) <= hi)
    prev_full = g["full"].shift(1, fill_value=False)
    g["wow"] = (g["rev"].pct_change() * 100).where(g["full"] & prev_full)
    return g


def heat(x: pd.DataFrame) -> pd.DataFrame:
    s = x.loc[x["is_sale"]]
    if s.empty:
        return pd.DataFrame()
    days = s.groupby("wd")["d"].nunique()
    p = s.pivot_table(index="wd", columns="hour", values="rev", aggfunc="sum", fill_value=0.0)
    return p.div(days, axis=0)


def _finish(g: pd.DataFrame) -> pd.DataFrame:
    total = g["rev"].sum()
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] != 0)
    g["share"] = (g["rev"] / total * 100) if total else 0.0
    g["ret_pct"] = (g["ret"] / g["sale"] * 100).where(g["sale"] != 0)
    g["disc_pct"] = (g["disc"] / g["list_vat"] * 100).where(g["list_vat"] != 0)
    g["avg_price"] = (g["gross_sale"] / g["qty"]).where(g["qty"] != 0)
    return g


AGG = dict(qty=("q_sale", "sum"), qty_ret=("q_ret", "sum"), rev=("rev", "sum"), sale=("sale", "sum"),
           ret=("ret", "sum"), cogs=("cogs", "sum"), profit=("profit", "sum"), disc=("disc", "sum"),
           list_vat=("list_vat", "sum"), checks=("doc_number", "nunique"))


def grouped(x: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Продажи по ключам; gross_sale — сумма продаж с НДС для средней цены."""
    if x.empty:
        return pd.DataFrame(columns=keys + list(AGG) + ["gross_sale", "margin", "share", "ret_pct",
                                                       "disc_pct", "avg_price"])
    agg = dict(AGG)
    if "name" not in keys and "article" in keys:
        agg["name"] = ("name", "first")
    g = x.assign(gross_sale=np.where(x["is_sale"], x["gross_vat"], 0.0)).groupby(
        keys, sort=False).agg(gross_sale=("gross_sale", "sum"), last=("d", "max"), **agg).reset_index()
    return _finish(g).sort_values("rev", ascending=False)


def with_stock(g: pd.DataFrame, st: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Добавляет к продажам остаток, его себестоимость и на сколько дней хватит (по продажам 28 дней)."""
    if st.empty:
        return g.assign(on_hand=np.nan, stock_cost=np.nan, cover=np.nan)
    s = st.groupby(keys).agg(on_hand=("on_hand", "sum"), stock_cost=("stock_cost", "sum"),
                             sold_28=("sold_28", "sum")).reset_index()
    out = g.merge(s, on=keys, how="outer") if not g.empty else s
    daily = out["sold_28"] / 28.0
    out["cover"] = (out["on_hand"].clip(lower=0) / daily).where(daily > 0)
    for c in ("rev", "qty", "profit"):
        out[c] = out[c].fillna(0.0) if c in out else 0.0
    return out.sort_values("rev", ascending=False)


def sellers(x: pd.DataFrame) -> pd.DataFrame:
    x = x[x["seller"] != ""]
    if x.empty:
        return pd.DataFrame()
    s = x[x["is_sale"]]
    g = x.groupby("seller").agg(rev=("rev", "sum"), profit=("profit", "sum"), ret=("ret", "sum"),
                                sale=("sale", "sum"), disc_man=("disc_man", "sum"), disc=("disc", "sum"),
                                list_vat=("list_vat", "sum"), qty=("q_sale", "sum")).reset_index()
    c = s.groupby("seller").agg(checks=("doc_number", "nunique"), gross_sale=("gross_vat", "sum"),
                                days=("d", "nunique")).reset_index()
    g = g.merge(c, on="seller", how="left").fillna({"checks": 0, "gross_sale": 0.0, "days": 0})
    g["avg_check"] = (g["gross_sale"] / g["checks"]).where(g["checks"] > 0)
    g["upt"] = (g["qty"] / g["checks"]).where(g["checks"] > 0)
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] != 0)
    g["disc_man_pct"] = (g["disc_man"] / g["list_vat"] * 100).where(g["list_vat"] != 0)
    g["ret_pct"] = (g["ret"] / g["sale"] * 100).where(g["sale"] != 0)
    g["share"] = g["rev"] / g["rev"].sum() * 100 if g["rev"].sum() else 0.0
    g["per_day"] = (g["rev"] / g["days"]).where(g["days"] > 0)
    return g.sort_values("rev", ascending=False)


def customers(x: pd.DataFrame, all_sales: pd.DataFrame) -> dict:
    """Чеки с картой лояльности: доля, покупатели, повторные; новые — первая покупка в периоде."""
    s = x[x["is_sale"]]
    checks = s.groupby("doc_number").agg(loyal=("loyal", "first"), cust=("customer_id", "first"),
                                         gross=("gross_vat", "sum"), month=("month", "first"))
    n = len(checks)
    lc = checks[checks["loyal"] & (checks["cust"] != "")]
    per = lc.groupby("cust").size()
    first = (all_sales[all_sales["is_sale"] & all_sales["loyal"] & (all_sales["customer_id"] != "")]
             .groupby("customer_id")["month"].min())
    m = lc.assign(first=lc["cust"].map(first))
    m["new"] = m["month"] == m["first"]
    monthly = (m.groupby(["month", "new"])["cust"].nunique().unstack(fill_value=0)
               .rename(columns={True: "new", False: "back"}).reset_index()) if not m.empty else pd.DataFrame()
    return {
        "checks": n, "loyal_checks": len(lc), "loyal_share": len(lc) / n * 100 if n else None,
        "loyal_rev_share": lc["gross"].sum() / checks["gross"].sum() * 100 if n and checks["gross"].sum() else None,
        "customers": len(per), "repeat": int((per >= 2).sum()),
        "repeat_share": (per >= 2).mean() * 100 if len(per) else None,
        "avg_loyal": lc["gross"].mean() if len(lc) else None,
        "avg_other": checks.loc[~checks.index.isin(lc.index), "gross"].mean() if n > len(lc) else None,
        "monthly": monthly,
    }


def payments(p: pd.DataFrame, gran: str) -> pd.DataFrame:
    if p.empty:
        return pd.DataFrame()
    key = p["d"] if gran == "day" else (p["d"] - pd.to_timedelta(p["d"].dt.weekday, unit="D")
                                        if gran == "week" else p["d"].dt.to_period("M").dt.to_timestamp())
    return p.assign(t=key).pivot_table(index="t", columns="method", values="amt", aggfunc="sum",
                                       fill_value=0.0).sort_index()


def stock_status(on_hand, sold_28, sold_90, cover) -> np.ndarray:
    status = np.full(len(on_hand), "ok", dtype=object)
    status[(on_hand > 0) & (sold_90 <= 0)] = "dead"
    status[(on_hand > 0) & (sold_28 > 0) & (cover < LOW_DAYS)] = "low"
    status[(on_hand <= 0) & (sold_28 > 0)] = "out"
    return status


def stock_by_article(st: pd.DataFrame) -> pd.DataFrame:
    """Остатки по магазину и артикулу (размеры сложены) — в десятки раз меньше строк для таблицы."""
    if st.empty:
        return st.assign(sizes=0)
    g = st.groupby(["store", "article"], sort=False).agg(
        name=("name", "first"), brand=("brand", "first"), tg=("tg", "first"), collection=("collection", "first"),
        on_hand=("on_hand", "sum"), sold_28=("sold_28", "sum"), sold_90=("sold_90", "sum"),
        last_sale=("last_sale", "max"), quiet_days=("quiet_days", "min"), nosale_days=("nosale_days", "min"), cost_unit=("cost_unit", "max"),
        retail_price=("retail_price", "max"), stock_cost=("stock_cost", "sum"), stock_retail=("stock_retail", "sum"),
        sizes=("size", "nunique")).reset_index()
    daily = g["sold_28"] / 28.0
    g["cover"] = (g["on_hand"].clip(lower=0) / daily).where(daily > 0)
    g["cost_unit"] = (g["stock_cost"] / g["on_hand"]).where(g["on_hand"] > 0, g["cost_unit"])   # средняя по размерам
    g["status"] = stock_status(g["on_hand"], g["sold_28"], g["sold_90"], g["cover"].fillna(np.inf))
    g["size"] = g["sizes"].map(lambda n: f"{n} разм." if n > 1 else "")
    return g


def stock_kpis(st: pd.DataFrame) -> dict:
    on = st[st["on_hand"] > 0]
    daily = st["sold_28"].sum() / 28.0
    return {
        "qty": on["on_hand"].sum(), "skus": len(on), "cost": st["stock_cost"].sum(),
        "retail": st["stock_retail"].sum(),
        "cover": on["on_hand"].sum() / daily if daily > 0 else None,
        "low": int((st["status"] == "low").sum()), "out": int((st["status"] == "out").sum()),
        "dead": int((st["status"] == "dead").sum()),
        "dead_cost": st.loc[st["status"] == "dead", "stock_cost"].sum(),
        "no_cost": int(((st["on_hand"] > 0) & st["cost_unit"].isna()).sum()),
    }


# ── сводка: последний день, неделя, месяц ──────────────────────────────────

def by_month(x: pd.DataFrame) -> pd.DataFrame:
    if x.empty:
        return pd.DataFrame(columns=["month", "rev", "profit", "margin", "checks", "avg_check", "disc_pct",
                                     "ret_pct", "qty", "upt", "days"])
    s = x[x["is_sale"]]
    g = x.groupby("month").agg(rev=("rev", "sum"), profit=("profit", "sum"), sale=("sale", "sum"),
                               ret=("ret", "sum"), disc=("disc", "sum"), qty=("q", "sum"), days=("d", "nunique"))
    c = s.groupby("month").agg(checks=("doc_number", "nunique"), gross=("gross_vat", "sum"),
                               list_vat=("list_vat", "sum"), units=("qty", "sum"))
    g = g.join(c).reset_index().fillna({"checks": 0, "gross": 0.0, "list_vat": 0.0, "units": 0.0})
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] != 0)
    g["avg_check"] = (g["gross"] / g["checks"]).where(g["checks"] > 0)
    g["upt"] = (g["units"] / g["checks"]).where(g["checks"] > 0)
    g["disc_pct"] = (g["disc"] / g["list_vat"] * 100).where(g["list_vat"] != 0)
    g["ret_pct"] = (g["ret"] / g["sale"] * 100).where(g["sale"] != 0)
    g["per_day"] = (g["rev"] / g["days"]).where(g["days"] > 0)
    g["mom"] = g["rev"].pct_change() * 100
    return g


def leaders(x: pd.DataFrame, col: str, n: int = 3) -> list[tuple[str, float]]:
    g = x.groupby(col)["rev"].sum()
    g = g[g.index != ""].sort_values(ascending=False)
    tot = x["rev"].sum()
    return [(k, v / tot * 100 if tot else 0.0) for k, v in g.head(n).items()]


def block(x: pd.DataFrame) -> dict:
    k = kpis(x)
    k["brands"] = leaders(x, "brand")
    k["tgs"] = leaders(x, "tg")
    k["days"] = x["d"].nunique()
    return k


def _slice(x: pd.DataFrame, a, b) -> pd.DataFrame:
    return x[(x["d"] >= a) & (x["d"] <= b)]


def summary(x: pd.DataFrame) -> dict:
    """Последний день с продажами, последняя полная неделя и месяц с начала — со сравнениями."""
    if x.empty:
        return {}
    last = x["d"].max()
    out = {"last": last}
    day = _slice(x, last, last)
    prev_same = [_slice(x, last - pd.Timedelta(days=7 * i), last - pd.Timedelta(days=7 * i)) for i in range(1, 5)]
    out["day"] = block(day)
    out["day_prev"] = block(prev_same[0])
    revs = [p["rev"].sum() for p in prev_same if not p.empty]
    out["day_avg4"] = sum(revs) / len(revs) if revs else None
    # неделя: последняя завершённая пн–вс (если последний день — воскресенье, то эта)
    wk_end = last if last.weekday() == 6 else last - pd.Timedelta(days=last.weekday() + 1)
    wk_start = wk_end - pd.Timedelta(days=6)
    out["week_range"] = (wk_start, wk_end)
    out["week"] = block(_slice(x, wk_start, wk_end))
    out["week_prev"] = block(_slice(x, wk_start - pd.Timedelta(days=7), wk_end - pd.Timedelta(days=7)))
    # месяц с начала по последний день и те же дни прошлого месяца
    m_start = last.replace(day=1)
    pm_start = (m_start - pd.Timedelta(days=1)).replace(day=1)
    pm_end = min(pm_start + pd.Timedelta(days=last.day - 1), m_start - pd.Timedelta(days=1))
    out["month_range"] = (m_start, last)
    out["month"] = block(_slice(x, m_start, last))
    out["month_prev"] = block(_slice(x, pm_start, pm_end))
    out["month_prev_range"] = (pm_start, pm_end)
    return out


# ── таблицы с подгрузкой страниц на сервере (infinite row model AG Grid) ──

def apply_request(df: pd.DataFrame, req: dict | None, search: str | None, search_cols: list[str]) -> pd.DataFrame:
    """Поиск, фильтры колонок и сортировка из запроса AG Grid — на сервере, по всей таблице."""
    x = df
    if search:
        s = search.strip().lower()
        hit = np.zeros(len(x), dtype=bool)
        for c in search_cols:
            if c in x:
                hit |= x[c].astype(str).str.lower().str.contains(s, regex=False).to_numpy()
        x = x[hit]
    for col, f in ((req or {}).get("filterModel") or {}).items():
        if col not in x:
            continue
        conds = f.get("conditions") or [f]
        masks = []
        for c in conds:
            t, v = c.get("type"), c.get("filter")
            if c.get("filterType") == "number":
                s = pd.to_numeric(x[col], errors="coerce")
                if v is None:
                    continue
                v = float(v)
                masks.append({"equals": s == v, "notEqual": s != v, "greaterThan": s > v,
                              "greaterThanOrEqual": s >= v, "lessThan": s < v, "lessThanOrEqual": s <= v,
                              "inRange": (s >= v) & (s <= float(c.get("filterTo") or v))}.get(t, s == s))
            else:
                s = x[col].astype(str).str.lower()
                v = str(v or "").lower()
                masks.append({"contains": s.str.contains(v, regex=False), "notContains": ~s.str.contains(v, regex=False),
                              "equals": s == v, "notEqual": s != v, "startsWith": s.str.startswith(v),
                              "endsWith": s.str.endswith(v)}.get(t, s.str.contains(v, regex=False)))
        if masks:
            m = masks[0]
            for mm in masks[1:]:
                m = (m | mm) if f.get("operator") == "OR" else (m & mm)
            x = x[m.to_numpy()]
    sort = (req or {}).get("sortModel") or []
    if sort:
        cols = [s["colId"] for s in sort if s.get("colId") in x]
        if cols:
            x = x.sort_values(cols, ascending=[s.get("sort") != "desc" for s in sort if s.get("colId") in x],
                              na_position="last", kind="stable")
    return x


def page(df: pd.DataFrame, req: dict | None) -> tuple[pd.DataFrame, int]:
    a = int((req or {}).get("startRow") or 0)
    b = int((req or {}).get("endRow") or a + 100)
    return df.iloc[a:b], len(df)


def weeks_table(x: pd.DataFrame, weeks) -> pd.DataFrame:
    """Те же показатели, что по месяцам, — по неделям пн–вс, новые сверху."""
    w = x.assign(month=x["week"])
    g = by_month(w)
    g = g[g["month"].isin(list(weeks))].iloc[::-1]
    g["label"] = [f"{a:%d.%m}–{(a + pd.Timedelta(days=6)):%d.%m.%Y}" for a in g["month"]]
    return g.drop(columns=["month"])
