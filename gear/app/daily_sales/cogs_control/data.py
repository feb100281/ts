# gear/app/daily_sales/cogs_control/data.py
"""Продажи без себестоимости (cr = 0 при списании по FIFO) — по дням и по USK.

Подставленная себестоимость — управленческая (adjusted_cogs_man).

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
    SUM(t.adjusted_cogs_man) FILTER (WHERE t.cr = 0) / 100.0 AS subst_cogs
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
        SUM(t.adjusted_cogs_man) FILTER (WHERE t.cr = 0) / 100.0 AS subst_cogs
    FROM base t
    WHERE t.cr_rev <> 0
      AND t.date_from::DATE BETWEEN ?::DATE AND ?::DATE
      {filters}
    GROUP BY 1
    HAVING COUNT(*) FILTER (WHERE t.cr = 0) > 0
),
-- приходные УПД с ценой по USK, раздельно по каналу строки (своему или УПД по умолчанию)
u AS (
    SELECT
        TRY_CAST(l.nm_id AS BIGINT) AS nm,
        SUM(l.upd_qty) FILTER (WHERE ch = 'wb') AS upd_qty,
        SUM(l.upd_qty) FILTER (WHERE ch = 'retail') AS retail_qty,
        SUM(l.upd_qty) FILTER (WHERE ch NOT IN ('wb', 'retail')) AS other_qty,
        MIN(d.date) FILTER (WHERE ch = 'wb') AS upd_first,
        MAX(d.date) FILTER (WHERE ch = 'wb') AS upd_last,
        MAX(d.date) FILTER (WHERE ch = 'retail') AS retail_last
    FROM (
        SELECT l.*, COALESCE(l.channel, d.default_channel, 'wb') AS ch
        FROM pg.public.upd_income_lines l
        JOIN pg.public.cards_upddocument d ON d.id = l.upd_document_id
        WHERE l.nm_id IS NOT NULL AND l.upd_price_vatless > 0
    ) l
    JOIN pg.public.cards_upddocument d ON d.id = l.upd_document_id
    WHERE TRY_CAST(l.nm_id AS BIGINT) IN (SELECT nm FROM s)
    GROUP BY 1
),
p AS (
    SELECT card_id AS nm, ANY_VALUE(COALESCE(sa_name, '')) AS sa
    FROM inventories.wb_product GROUP BY 1
),
-- все артикулы продавца, входящие в USK (карточка + её варианты)
sa_of AS (
    SELECT DISTINCT TRY_CAST(usk AS BIGINT) AS nm, UPPER(TRIM(sa_name)) AS sa
    FROM inventories.usk WHERE sa_name IS NOT NULL
    UNION
    SELECT card_id, UPPER(TRIM(sa_name)) FROM inventories.wb_product WHERE sa_name IS NOT NULL
),
-- строки УПД с этими артикулами, не привязанные к карточке (живые данные)
unl AS (
    SELECT a.nm,
           COUNT(*) AS unl_lines,
           SUM(l.upd_qty) AS unl_qty,
           STRING_AGG(DISTINCT d.number, ', ') AS unl_upd
    FROM sa_of a
    JOIN pg.public.upd_income_lines l ON UPPER(TRIM(l.upd_sa_name)) = a.sa AND l.nm_id IS NULL
    JOIN pg.public.cards_upddocument d ON d.id = l.upd_document_id
    WHERE a.nm IN (SELECT nm FROM s)
    GROUP BY 1
)
SELECT s.*, p.sa, u.upd_qty, u.retail_qty, u.other_qty, u.upd_first, u.upd_last, u.retail_last,
       COALESCE(unl.unl_lines, 0) AS unl_lines, unl.unl_qty, unl.unl_upd
FROM s
LEFT JOIN u ON u.nm = s.nm
LEFT JOIN p ON p.nm = s.nm
LEFT JOIN unl ON unl.nm = s.nm
ORDER BY s.no_cost DESC
"""

# причина → что сделать
REASONS = {
    "unlinked": ("🟡 УПД есть, но строки не привязаны к карточке",
                 "В админке УПД: отметить указанные УПД → «Привязать карточки и размеры по артикулу»"),
    "retail_only": ("🟣 Есть только УПД с каналом «Розница»",
                    "Товар закупался под розницу, а продаётся на WB. Если он переведён на WB — "
                    "поменять канал строк УПД на «ВБ» (в админке УПД)"),
    "retail_left": ("🟣 Приходы «ВБ» закончились, есть УПД «Розница»",
                    "Вероятно, на WB продаётся товар из розничных приходов. Если так — "
                    "поменять канал этих строк УПД на «ВБ»"),
    "no_upd": ("🔴 Нет ни одного приходного УПД",
               "Завести УПД на этот товар или проверить, откуда он пришёл"),
    "late": ("🟠 УПД датирован позже продажи",
             "Проверить дату УПД; после пересчёта списаний себестоимость подтянется"),
    "used_up": ("⚠️ Приходы по УПД закончились",
                "Количество по всем УПД уже списано на прошлые продажи — нужен новый УПД "
                "(или это старые остатки / возвраты)"),
}


def _reason_key(r) -> str:
    if r.unl_lines:
        return "unlinked"
    wb = 0 if pd.isna(r.upd_qty) else r.upd_qty
    retail = 0 if pd.isna(r.retail_qty) else r.retail_qty
    if not wb and retail:
        return "retail_only"
    if not wb:
        return "no_upd"
    if pd.notna(r.upd_first) and pd.notna(r.last_sale) and r.upd_first > r.last_sale:
        return "late"
    if retail:
        return "retail_left"
    return "used_up"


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
        keys = [_reason_key(r) for r in arts.itertuples(index=False)]
        arts["reason"] = [REASONS[k][0] for k in keys]
        arts["action"] = [REASONS[k][1] for k in keys]
    if arts.empty:
        reasons = pd.DataFrame()
    else:
        reasons = (arts.groupby(["reason", "action"])
                   .agg(arts=("nm", "count"), units=("no_cost", "sum"),
                        no_cost_revenue=("no_cost_revenue", "sum"))
                   .reset_index().sort_values("units", ascending=False))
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
