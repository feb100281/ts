# ts_bot/fin.py
"""Финансы армянских компаний: остатки на счетах и в кассе, движение денег, займы, курс, мен пак."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pandas as pd


def _am_owner_ids() -> list[int]:
    from corporate.models import Owners
    return list(Owners.objects.exclude(country="RU").values_list("id", flat=True))


def name_map() -> dict[str, str]:
    """Переводы наименований с армянского (справочник RetailSaleName, правится на сайте)."""
    from sales.models import RetailSaleName
    try:
        return {n: r for n, r in RetailSaleName.objects.exclude(name_ru="").values_list("name", "name_ru")}
    except Exception:
        return {}


# ── курсы ЦБ РФ (руб. за единицу валюты) ───────────────────────────────────

def rates_on(d: date, currencies) -> dict[str, float]:
    """Последний известный курс на дату или раньше; рубль = 1."""
    from macro.models import CurrencyRate
    out = {"RUB": 1.0}
    for cur in set(currencies) - {"RUB"}:
        r = (CurrencyRate.objects.filter(base_currency="RUB", currency=cur, date__lte=d)
             .order_by("-date").values_list("rate", flat=True).first())
        if r is not None:
            out[cur] = float(r)
    return out


def amd_fx(today: date | None = None) -> dict | None:
    """Курс драма к рублю за 100 AMD: сегодня, день назад, месяц назад, начало года."""
    from macro.models import CurrencyRate
    today = today or date.today()
    qs = CurrencyRate.objects.filter(base_currency="RUB", currency="AMD")

    def at(d):
        row = qs.filter(date__lte=d).order_by("-date").values("date", "rate").first()
        return (row["date"], float(row["rate"]) * 100) if row else (None, None)

    d0, r0 = at(today + timedelta(days=1))          # ЦБ публикует курс на завтра
    if r0 is None:
        return None
    _, r1 = at(d0 - timedelta(days=1))
    _, r30 = at(d0 - timedelta(days=30))
    _, ry = at(date(d0.year, 1, 1))
    pct = lambda a, b: (a / b - 1) * 100 if a and b else None   # noqa: E731
    return {"date": d0, "rate": r0, "d1": pct(r0, r1), "d30": pct(r0, r30), "ytd": pct(r0, ry),
            "prev": r1}


# ── остатки на счетах ──────────────────────────────────────────────────────

def balances(on: date | None = None) -> dict:
    """Остаток каждого счёта по последней выписке, закончившейся не позже даты."""
    from treasury.models import BankStatements
    owners = _am_owner_ids()
    qs = BankStatements.objects.filter(owner_id__in=owners, ba__isnull=False, eb__isnull=False)
    if on:
        qs = qs.filter(finish__lte=on)
    rows = (qs.order_by("ba_id", "-finish", "-id").distinct("ba_id")
            .values("ba_id", "ba__account", "ba__currency", "ba__bank__name", "ba__is_active", "owner__name",
                    "finish", "eb"))
    rows = [r for r in rows if r["ba__is_active"] is not False or (r["eb"] or 0) != 0]
    ref = on or max((r["finish"] for r in rows), default=date.today())
    fx = rates_on(ref, [r["ba__currency"] or "AMD" for r in rows] + ["AMD"])
    amd = fx.get("AMD")
    out = []
    for r in rows:
        cur = r["ba__currency"] or "AMD"
        eb = float(r["eb"] or 0)
        rub = eb * fx[cur] if cur in fx else None
        acc = r["ba__account"] or ""
        cash = "касс" in acc.lower() or "касс" in (r["ba__bank__name"] or "").lower()
        out.append({"owner": r["owner__name"], "bank": "Касса" if cash else (r["ba__bank__name"] or ""),
                    "account": acc, "currency": cur, "eb": eb, "date": r["finish"], "cash": cash,
                    "rub": rub, "amd": rub / amd if rub is not None and amd else None})
    out.sort(key=lambda x: (x["owner"] or "", not x["cash"], -(x["amd"] or 0)))
    return {"rows": out, "on": ref, "fx": fx, "total_amd": sum(x["amd"] or 0 for x in out),
            "total_rub": sum(x["rub"] or 0 for x in out), "last": max((x["date"] for x in out), default=None)}


def statement_dates() -> list[date]:
    """Даты, на которые есть остатки (окончания выписок), новые сверху."""
    from treasury.models import BankStatements
    return list(BankStatements.objects.filter(owner_id__in=_am_owner_ids(), finish__isnull=False)
                .order_by("-finish").values_list("finish", flat=True).distinct()[:400])


# ── движение денег по статьям ──────────────────────────────────────────────

def moves(d1: date, d2: date) -> dict:
    """Поступления и списания по статьям CF в валюте учёта (драм), без внутригрупповых — отдельно."""
    from treasury.models import CfData
    qs = CfData.objects.filter(owner_id__in=_am_owner_ids(), date__gte=d1, date__lte=d2)
    rows = list(qs.values("cfitem__code", "cfitem__name", "intercompany", "dt", "cr", "dt_eq", "cr_eq",
                          "cp_final__name", "cp__name", "cp_bs_name", "date"))
    df = pd.DataFrame(rows)
    if df.empty:
        return {"items": pd.DataFrame(), "cps": pd.DataFrame(), "d1": d1, "d2": d2, "unassigned": 0, "n": 0}
    for a, b in (("dt", "dt_eq"), ("cr", "cr_eq")):
        df[a] = df[b].where(df[b].notna(), df[a]).map(lambda v: float(v) if isinstance(v, Decimal) else (v or 0.0))
    df["item"] = (df["cfitem__code"].fillna("") + " " + df["cfitem__name"].fillna("")).str.strip()
    df.loc[df["item"] == "", "item"] = "Не разнесено"
    df["cp"] = df["cp_final__name"].fillna(df["cp__name"]).fillna(df["cp_bs_name"]).fillna("—")
    items = (df.groupby("item").agg(inflow=("dt", "sum"), outflow=("cr", "sum"), n=("dt", "size"))
             .reset_index())
    items["net"] = items["inflow"] - items["outflow"]
    items = items.sort_values("net", key=lambda s: -s.abs())
    cps = (df.groupby("cp").agg(inflow=("dt", "sum"), outflow=("cr", "sum"), n=("dt", "size")).reset_index())
    cps["net"] = cps["inflow"] - cps["outflow"]
    return {"items": items, "cps": cps.sort_values("net", key=lambda s: -s.abs()), "d1": d1, "d2": d2,
            "unassigned": int((df["item"] == "Не разнесено").sum()), "n": len(df),
            "inflow": df["dt"].sum(), "outflow": df["cr"].sum(), "ops": df}


# ── займы ──────────────────────────────────────────────────────────────────

def loans(on: date | None = None) -> pd.DataFrame:
    """Займы армянских компаний по расчёту начислений (gl.borrowings_tp) и условиям договоров."""
    from contracts.models import Contracts
    from gear.app.loans.data import get_loans_snapshot
    on = on or date.today()
    try:
        df = get_loans_snapshot(on.isoformat())
    except Exception:
        return pd.DataFrame()
    if df.empty:
        return df
    am = dict(Contracts.objects.filter(owner_id__in=_am_owner_ids(), id__in=list(df["contract_id"]))
              .values_list("id", "owner__name"))
    df = df[df["contract_id"].isin(am)].copy()
    if df.empty:
        return df
    df["owner"] = df["contract_id"].map(am)
    for col in ("total_drawdown", "total_repaid", "total_interest_accrued", "total_interest_repaid", "contract_amount",
                "rate", "ending_balance", "interest_balance", "total_debt", "condition_rate",
                "condition_contract_amount", "penalty_rate"):
        if col in df:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    df["rate_pct"] = df["condition_rate"].where(df["condition_rate"].notna(), df["rate"])
    df["rate_pct"] = df["rate_pct"].map(lambda v: v * 100 if pd.notna(v) and 0 < v < 1 else v)
    df["currency"] = df["currency"].fillna("RUB")
    df["amount"] = df["condition_contract_amount"].where(df["condition_contract_amount"].fillna(0) > 0,
                                                         df["contract_amount"])
    df["days_left"] = (pd.to_datetime(df["repayment_date"]) - pd.Timestamp(on)).dt.days
    df["closed"] = (df["total_debt"].abs() < 0.01) & (df["total_drawdown"] > 0)
    return df.sort_values(["closed", "repayment_date"], na_position="last")


# ── продажи для мен пака (файл из 1С) ──────────────────────────────────────

def manpack_months() -> pd.DataFrame:
    """Продажи из загруженных файлов 1С по месяцам: выручка без НДС, себестоимость, возвраты."""
    from django.db.models import Count, Sum
    from sales.models import RetailSale
    rows = (RetailSale.objects.filter(owner_id__in=_am_owner_ids())
            .values("period", "kind").annotate(rev=Sum("amount_novat"), gross=Sum("amount"),
                                               cost=Sum("cost_total"), qty=Sum("qty"),
                                               checks=Count("doc_number", distinct=True)))
    df = pd.DataFrame(list(rows))
    if df.empty:
        return df
    for c in ("rev", "gross", "cost", "qty"):
        df[c] = df[c].astype(float)
    sign = df["kind"].map({"sale": 1.0, "return": -1.0}).fillna(1.0)
    df = df.assign(rev_s=df["rev"] * sign, cost_s=df["cost"] * sign, qty_s=df["qty"] * sign,
                   ret=df["rev"].where(df["kind"] == "return", 0.0),
                   chk=df["checks"].where(df["kind"] == "sale", 0))
    g = df.groupby("period").agg(rev=("rev_s", "sum"), cost=("cost_s", "sum"), qty=("qty_s", "sum"),
                                 ret=("ret", "sum"), checks=("chk", "sum")).reset_index()
    g["profit"] = g["rev"] - g["cost"]
    g["margin"] = (g["profit"] / g["rev"] * 100).where(g["rev"] != 0)
    return g.sort_values("period")


# ── остатки на конец дня (снимки ночной загрузки) ──────────────────────────

def stock_dates() -> list[date]:
    from sales.models import AmDwhStockDaily
    try:
        return list(AmDwhStockDaily.objects.order_by("-d").values_list("d", flat=True).distinct()[:800])
    except Exception:
        return []


def stock_on(d: date) -> tuple[date | None, pd.DataFrame]:
    """Снимок на дату или ближайший раньше неё."""
    from sales.models import AmDwhStockDaily
    try:
        snap = AmDwhStockDaily.objects.filter(d__lte=d).order_by("-d").values_list("d", flat=True).first()
    except Exception:
        return None, pd.DataFrame()
    if not snap:
        return None, pd.DataFrame()
    rows = list(AmDwhStockDaily.objects.filter(d=snap).values(
        "store", "article", "name", "brand", "tg", "collection", "category", "on_hand", "cost_unit", "retail_price",
        "rate_rub"))
    df = pd.DataFrame(rows)
    for c in ("on_hand", "cost_unit", "retail_price", "rate_rub"):
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    for c in ("store", "article", "name", "brand", "tg", "collection", "category"):
        df[c] = df[c].fillna("").astype(str)
    return snap, df
