# gear/app/payroll/data.py
"""Строки расчётных ведомостей (payroll.PayrollLine) в памяти процесса, с курсом к рублю."""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

from .config import MONEY, SIG_EVERY

_cache: dict = {"at": 0.0, "sig": None, "df": None}
NO_PERSON = "Без разбивки по сотрудникам"
RAW = ["accrued", "base", "hourly", "other", "vacation", "sick", "final", "income_tax", "pension", "stamp",
       "insurance", "withheld_other", "paid", "to_pay", "employer"]


def _signature():
    from django.db.models import Count, Max, Sum
    from payroll.models import PayrollLine
    a = PayrollLine.objects.aggregate(n=Count("id"), m=Max("id"), t=Max("loaded_at"), c=Sum("counterparty_id"),
                                      k=Count("counterparty_id"), p=Sum("contract__position_id"))
    from payroll.models import Position
    return tuple(a.values()) + (hash(tuple(Position.objects.order_by("id").values_list("name", "aliases"))),)


def load(force: bool = False) -> pd.DataFrame:
    now = time.time()
    if not force and _cache["df"] is not None and now - _cache["at"] < SIG_EVERY:
        return _cache["df"]
    sig = _signature()
    if not force and _cache["df"] is not None and sig == _cache["sig"]:
        _cache["at"] = now
        return _cache["df"]
    _cache.update(at=now, sig=sig, df=_read())
    return _cache["df"]


def _read() -> pd.DataFrame:
    from payroll.models import PayrollLine
    cols = ["id", "owner_id", "owner__name", "owner__currency", "period", "person_key", "tab_no", "name_ru",
            "name_orig", "department", "position_ru", "position", "counterparty_id", "counterparty__name",
            "contract_id", "contract__position__name", "source_file", *RAW]
    df = pd.DataFrame.from_records(PayrollLine.objects.values(*cols), columns=cols)
    df = df.rename(columns={"owner__name": "company", "owner__currency": "cur", "counterparty__name": "cp",
                            "contract__position__name": "pos_contract"})
    for c in RAW:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0).astype(float)
    df["period"] = pd.to_datetime(df["period"])
    df["cur"] = df["cur"].fillna("RUB").str.upper()
    df["name"] = df["cp"].fillna(df["name_ru"].where(df["name_ru"] != "", df["name_orig"]))
    from payroll.models import Position
    lk = Position.lookup()                         # сокращения из ведомостей → название в справочнике
    df["pos_ved"] = (df["position_ru"].where(df["position_ru"] != "", df["position"]).fillna("")
                     .map(lambda v: lk.get(Position.norm(v), " ".join(str(v).split()))))
    df["pos_contract"] = df["pos_contract"].fillna("")
    # должность: из ведомости, а если там пусто — из трудового договора
    df["position_ru"] = df["pos_ved"].where(df["pos_ved"] != "", df["pos_contract"])
    df["matched"] = df["counterparty_id"].notna() | (df["name_orig"] == NO_PERSON)   # взносы без сотрудника
    # один человек — один контрагент: разные написания ФИО в ведомостях сводятся к нему
    cp = df["counterparty_id"].astype("Int64").astype(str)
    df["who"] = np.where(df["counterparty_id"].notna(), "cp" + df["owner_id"].astype(str) + "_" + cp,
                         df["person_key"])
    df["rate"] = _rates(df)
    return df


def _rates(df: pd.DataFrame) -> np.ndarray:
    """Курс к рублю на последний день месяца (как в P&L)."""
    out = np.ones(len(df))
    curs = [c for c in df["cur"].unique() if c != "RUB"]
    if not curs:
        return out
    from macro.models import CurrencyRate
    r = pd.DataFrame.from_records(CurrencyRate.objects.filter(currency__in=curs, base_currency="RUB")
                                  .values("currency", "date", "rate"))
    if r.empty:
        return out
    r["date"] = pd.to_datetime(r["date"])
    r["rate"] = r["rate"].astype(float)
    left = df[["cur", "period"]].reset_index()
    left["on"] = left["period"] + pd.offsets.MonthEnd(0)          # курс на последний день месяца
    left = left.sort_values("on")
    m = pd.merge_asof(left, r.sort_values("date"), left_on="on", right_on="date",
                      left_by="cur", right_by="currency", direction="backward")
    m = m.set_index("index").reindex(df.index)
    vals = np.where(df["cur"] == "RUB", 1.0, m["rate"].to_numpy(dtype=float))
    return np.nan_to_num(vals, nan=0.0)


def companies(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []
    g = df.groupby(["owner_id", "company", "cur"]).size().reset_index()
    return [{"value": str(r.owner_id), "label": r.company, "cur": r.cur} for r in g.itertuples()]


def people(df: pd.DataFrame, company=None) -> list[dict]:
    """Сотрудники для фильтра: value — who (контрагент или ключ), label — ФИО (и компания, если компаний несколько)."""
    x = df.loc[df["name_orig"] != NO_PERSON]
    if company:
        x = x.loc[x["owner_id"] == int(company)]
    if x.empty:
        return []
    g = (x.sort_values("period").groupby("who")
         .agg(name=("name", "last"), company=("company", "last"), position=("position_ru", "last"))
         .reset_index().sort_values(["name", "company"]))
    many = g["company"].nunique() > 1
    out, seen = [], {}
    for r in g.itertuples():
        label = f"{r.name} · {r.company}" if many else str(r.name)
        if label in seen:                              # тёзки — различаем по должности
            label = f"{label} · {r.position or r.who[-6:]}"
        seen[label] = 1
        out.append({"value": r.who, "label": label})
    return out


def prepare(df: pd.DataFrame, company, d1, d2, currency: str, persons=None) -> pd.DataFrame:
    m = np.ones(len(df), dtype=bool)
    if company:
        m &= (df["owner_id"] == int(company)).to_numpy()
    if persons:
        m &= df["who"].isin(persons).to_numpy()
    if d1:
        m &= (df["period"] >= pd.Timestamp(d1).replace(day=1)).to_numpy()
    if d2:
        m &= (df["period"] <= pd.Timestamp(d2)).to_numpy()
    x = df.loc[m].copy()
    if currency == "RUB":
        k = x["rate"].to_numpy()
    else:                                          # своя валюта; чужие компании — через рубль
        k = np.ones(len(x))
        other = (x["cur"] != currency).to_numpy()
        if other.any():
            rub = x["rate"].to_numpy()
            tgt = _target_rate(x["period"], currency)
            k = np.where(other, np.divide(rub, tgt, out=np.zeros_like(rub), where=tgt > 0), 1.0)
    for c in RAW:
        x[c] = x[c] * k
    x["net"] = x["accrued"] - x["income_tax"] - x["pension"] - x["stamp"] - x["insurance"]
    x["taxes"] = x["income_tax"] + x["pension"] + x["stamp"] + x["insurance"] + x["employer"]
    x["fot"] = x["accrued"] + x["employer"]
    return x


def _target_rate(periods: pd.Series, cur: str) -> np.ndarray:
    if cur == "RUB":
        return np.ones(len(periods))
    from macro.models import CurrencyRate
    r = pd.DataFrame.from_records(CurrencyRate.objects.filter(currency=cur, base_currency="RUB").values("date", "rate"))
    if r.empty:
        return np.zeros(len(periods))
    r["date"] = pd.to_datetime(r["date"])
    r["rate"] = r["rate"].astype(float)
    left = pd.DataFrame({"period": pd.to_datetime(periods.to_numpy()) + pd.offsets.MonthEnd(0)}) \
        .reset_index().sort_values("period")
    m = pd.merge_asof(left, r.sort_values("date"), left_on="period", right_on="date", direction="backward")
    return m.set_index("index").sort_index()["rate"].fillna(0).to_numpy()


def by_month(x: pd.DataFrame) -> pd.DataFrame:
    if x.empty:
        return pd.DataFrame()
    g = x.groupby("period").agg(**{c: (c, "sum") for c in MONEY}, people=("who", "nunique")).reset_index()
    g["avg"] = g["accrued"] / g["people"].where(g["people"] > 0)
    return g


def kpis(x: pd.DataFrame) -> dict:
    if x.empty:
        return {}
    m = by_month(x)
    last = x["period"].max()
    cur_people = set(x.loc[x["period"] == last, "who"])
    prev = x.loc[x["period"] < last, "period"].max()
    prev_people = set(x.loc[x["period"] == prev, "who"]) if pd.notna(prev) else set()
    return {
        "fot": x["fot"].sum(), "accrued": x["accrued"].sum(), "net": x["net"].sum(), "taxes": x["taxes"].sum(),
        "income_tax": x["income_tax"].sum(), "other_tax": x["taxes"].sum() - x["income_tax"].sum(),
        "people": len(cur_people), "last": last, "hired": len(cur_people - prev_people) if prev_people else None,
        "left": len(prev_people - cur_people) if prev_people else None,
        "avg": m["avg"].mean(), "months": len(m),
        "leave": x["vacation"].sum() + x["sick"].sum(), "final": x["final"].sum(),
        "unmatched": x.loc[~x["matched"], "person_key"].nunique(),
    }


def grouped(x: pd.DataFrame, level: str) -> pd.DataFrame:
    if x.empty:
        return pd.DataFrame()
    if level == "rows":
        g = x.copy()
        g["months"] = 1
        g["avg"] = g["accrued"]
        return g.sort_values(["period", "department", "name"])
    keys = {"person": ["who"], "month": ["period"], "dept": ["department"],
            "position": ["position_ru"]}[level]
    agg = {c: (c, "sum") for c in MONEY}
    agg.update(months=("period", "nunique"), people=("who", "nunique"), first=("period", "min"),
               last=("period", "max"))
    if level == "person":
        agg.update(name=("name", "last"), department=("department", "last"), position_ru=("position_ru", "last"),
                   company=("company", "last"), matched=("matched", "max"))
    g = x.sort_values("period").groupby(keys).agg(**agg).reset_index()
    g["avg"] = g["accrued"] / g["months"].where(g["months"] > 0) if level == "person" else \
        g["accrued"] / g["people"].where(g["people"] > 0) / g["months"].where(g["months"] > 0)
    total = g["fot"].sum()
    g["share"] = g["fot"] / total * 100 if total else None
    return g


# ---------------------------------------------------------------- сопоставление
def unmatched(df: pd.DataFrame, company=None, everyone: bool = False) -> pd.DataFrame:
    """Сотрудники (компания × ключ): несопоставленные или все, с текущим контрагентом."""
    x = df if everyone else df.loc[~df["matched"]]
    x = x.loc[x["name_orig"] != NO_PERSON]
    if company:
        x = x.loc[x["owner_id"] == int(company)]
    if x.empty:
        return pd.DataFrame(columns=["owner_id", "person_key", "company", "name_ru", "name_orig", "position_ru",
                                     "pos_ved", "pos_contract", "contract_id", "months", "last", "accrued",
                                     "cp_id", "cp"])
    x = x.assign(**{c: x[c].replace("", np.nan) for c in ("position_ru", "pos_ved", "pos_contract")})
    g = (x.sort_values("period").groupby(["owner_id", "person_key"])
         .agg(company=("company", "last"), name_ru=("name_ru", "last"), name_orig=("name_orig", "last"),
              position_ru=("position_ru", "last"), pos_ved=("pos_ved", "last"),
              pos_contract=("pos_contract", "last"), contract_id=("contract_id", "last"),
              months=("period", "nunique"), last=("period", "max"),
              accrued=("accrued", "sum"), cp_id=("counterparty_id", "last"), cp=("cp", "last"))
         .reset_index())
    for c in ("position_ru", "pos_ved", "pos_contract"):
        g[c] = g[c].fillna("")
    return g.sort_values(["company", "name_ru"])


def labor_counterparties(owner_ids) -> dict:
    """{owner_id: [(cp_id, contract_id, «ФИО · ИНН»)]} — контрагенты с трудовым договором."""
    from contracts.models import Contracts
    out: dict = {}
    seen = set()
    for c in (Contracts.objects.filter(owner_id__in=list(owner_ids), title__title__icontains="трудов")
              .select_related("cp").order_by("cp__name", "-date")):
        if (c.owner_id, c.cp_id) in seen:
            continue
        seen.add((c.owner_id, c.cp_id))
        out.setdefault(c.owner_id, []).append((c.cp_id, c.id, f"{c.cp.name} · {c.cp.tax_id}"))
    return out


def positions() -> list[str]:
    from payroll.models import Position
    return list(Position.objects.order_by("name").values_list("name", flat=True))


def no_position(df: pd.DataFrame, company=None) -> pd.DataFrame:
    """Сотрудники без должности ни в ведомости, ни в трудовом договоре."""
    g = unmatched(df, company, everyone=True)
    if g.empty:
        return g
    g = g.loc[(g["pos_ved"].fillna("") == "") & (g["pos_contract"].fillna("") == "")].copy()
    g["name"] = g["cp"].fillna(g["name_ru"])
    g["has_contract"] = g["contract_id"].notna().map({True: "да", False: "нет — сначала сопоставьте"})
    g["position_new"] = ""
    return g.sort_values(["company", "name"])
