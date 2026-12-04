# gear/app/daily_sales/cogs_control/data.py
"""Продажи без себестоимости (cr = 0 при списании по FIFO) — по дням и по USK.

Источник — та же временная таблица base, что у вкладки «Данные»
(inventories.inv_gl_final + флаги storage_flag). Суммы в base — в копейках.
УПД по USK — inventories.upd_income / upd_documents, только строки с ценой.
"""
from __future__ import annotations

import pandas as pd

from conns import get_duckdb_conn_with_opt

from ...data.base import DashboardData
from ...data.queries import BASE_QUERY, ensure_wb_aux

DAYS_SQL = """
SELECT
    t.date_from::DATE AS d,
    COUNT(*) AS sold,
    COUNT(*) FILTER (WHERE t.cr = 0) AS no_cost,
    COUNT(*) FILTER (WHERE t.storage_flag = 'Нет на складе') AS no_stock,
    COUNT(*) FILTER (WHERE t.storage_flag = 'Нет приходов') AS no_income,
    SUM(t.cr_rev) / 100.0 AS revenue,
    SUM(t.cr_rev) FILTER (WHERE t.cr = 0) / 100.0 AS no_cost_revenue,
    SUM(t.adjusted_cogs) FILTER (WHERE t.cr = 0) / 100.0 AS subst_cogs
FROM base t
WHERE t.cr_rev <> 0
  AND t.date_from::DATE BETWEEN ?::DATE AND ?::DATE
  {filters}
GROUP BY 1
ORDER BY 1 DESC
"""

ARTS_SQL = """
WITH s AS (
    SELECT
        t.usk AS nm,
        ANY_VALUE(t.brand) AS brand,
        ANY_VALUE(t.subject_name) AS category,
        ANY_VALUE(t.title) AS title,
        COUNT(*) AS sold,
        COUNT(*) FILTER (WHERE t.cr = 0) AS no_cost,
        COUNT(*) FILTER (WHERE t.storage_flag = 'Нет на складе') AS no_stock,
        COUNT(*) FILTER (WHERE t.storage_flag = 'Нет приходов') AS no_income,
        MIN(t.date_from::DATE) FILTER (WHERE t.cr = 0) AS first_sale,
        MAX(t.date_from::DATE) FILTER (WHERE t.cr = 0) AS last_sale,
        COUNT(DISTINCT t.date_from::DATE) FILTER (WHERE t.cr = 0) AS days,
        SUM(t.cr_rev) FILTER (WHERE t.cr = 0) / 100.0 AS no_cost_revenue,
        SUM(t.adjusted_cogs) FILTER (WHERE t.cr = 0) / 100.0 AS subst_cogs
    FROM base t
    WHERE t.cr_rev <> 0
      AND t.date_from::DATE BETWEEN ?::DATE AND ?::DATE
      {filters}
    GROUP BY 1
    HAVING COUNT(*) FILTER (WHERE t.cr = 0) > 0
),
u AS (
    SELECT
        TRY_CAST(ui.nm_id AS BIGINT) AS nm,
        SUM(ui.upd_qty) FILTER (WHERE ui.upd_price_vatless > 0) AS upd_qty,
        MIN(ud.date::DATE) FILTER (WHERE ui.upd_price_vatless > 0) AS upd_first,
        MAX(ud.date::DATE) FILTER (WHERE ui.upd_price_vatless > 0) AS upd_last
    FROM inventories.upd_income ui
    LEFT JOIN inventories.upd_documents ud ON ud.id = ui.upd_document_id
    WHERE ui.nm_id IS NOT NULL
    GROUP BY 1
),
p AS (
    SELECT card_id AS nm, ANY_VALUE(COALESCE(sa_name, '')) AS sa
    FROM inventories.wb_product GROUP BY 1
)
SELECT s.*, p.sa, u.upd_qty, u.upd_first, u.upd_last
FROM s
LEFT JOIN u ON u.nm = s.nm
LEFT JOIN p ON p.nm = s.nm
ORDER BY s.no_cost DESC
"""

REASON_NO_UPD = "🔴 Нет приходных УПД"
REASON_LATE = "🟠 УПД позже продажи"
REASON_QTY = "⚠️ УПД есть раньше продажи — не хватило по FIFO или списания не пересчитаны"


def _reason(r) -> str:
    if pd.isna(r.upd_qty) or not r.upd_qty:
        return REASON_NO_UPD
    if pd.notna(r.upd_first) and pd.notna(r.last_sale) and r.upd_first > r.last_sale:
        return REASON_LATE
    return REASON_QTY


def collect(start, end, cat_list=None, brand_list=None, gender_list=None) -> dict:
    dd = DashboardData()
    with get_duckdb_conn_with_opt() as con:
        dd.con = con
        ensure_wb_aux(con)
        con.execute(BASE_QUERY)
        flt, params = dd._build_sales_filters(cat_list, gender_list, brand_list)
        days = con.execute(DAYS_SQL.format(filters=flt), [start, end, *params]).df()
        arts = con.execute(ARTS_SQL.format(filters=flt), [start, end, *params]).df()
    for df in (days, arts):
        for c in ("no_cost_revenue", "subst_cogs", "revenue"):
            if c in df:
                df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    if not days.empty:
        days["no_cost_pct"] = 100.0 * days["no_cost"] / days["sold"]
    if not arts.empty:
        arts["no_cost_pct"] = 100.0 * arts["no_cost"] / arts["sold"]
        arts["reason"] = [_reason(r) for r in arts.itertuples(index=False)]
    reasons = (arts.groupby("reason").agg(arts=("nm", "count"), units=("no_cost", "sum"))
               .reset_index() if not arts.empty else pd.DataFrame())
    kpi = {
        "sold": int(days["sold"].sum()) if not days.empty else 0,
        "no_cost": int(days["no_cost"].sum()) if not days.empty else 0,
        "no_stock": int(days["no_stock"].sum()) if not days.empty else 0,
        "no_income": int(days["no_income"].sum()) if not days.empty else 0,
        "arts": int(len(arts)),
        "no_cost_revenue": float(days["no_cost_revenue"].sum()) if not days.empty else 0.0,
        "subst_cogs": float(days["subst_cogs"].sum()) if not days.empty else 0.0,
    }
    return {"days": days, "arts": arts, "reasons": reasons, "kpi": kpi}
