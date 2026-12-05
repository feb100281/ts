# app_wb/management/commands/inventories.py
import os
import duckdb
from duckdb import DuckDBPyConnection
import json
from django.core.management.base import BaseCommand, CommandError
from django.db import models
from django.db import transaction
from django.db import connection

from dotenv import load_dotenv

from conns import get_duckdb_conn_with_opt

import psycopg
from psycopg.rows import dict_row
from psycopg import Connection
import pandas as pd
import numpy as np

from cards.models import WbProduct, UPDData, USK, UskUpd, UpdDocument

load_dotenv()


DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME")


# Нормализация размера: регистр, пробелы, запятая, кириллица-двойники латиницы
SIZE_NORM = (
    "replace(regexp_replace(translate(upper(trim({x})), 'ХМСЕОАВКРТН', 'XMCEOABKPTH'), "
    "'\s+', '', 'g'), ',', '.')"
)

# chrt_id по карточке и размеру УПД: только пустые строки и только однозначное совпадение
FILL_CHRT = f"""
WITH s AS (
    SELECT nm_id, {SIZE_NORM.format(x='tech_size')} AS sz, min(chrt_id) AS chrt_id
    FROM wb_sizes
    WHERE tech_size IS NOT NULL
    GROUP BY 1, 2
    HAVING count(*) = 1
)
UPDATE upd_income_lines u
SET chrt_id = s.chrt_id
FROM s
WHERE u.chrt_id IS NULL
  AND u.nm_id = s.nm_id
  AND u.upd_size IS NOT NULL
  AND {SIZE_NORM.format(x='u.upd_size')} = s.sz
"""

LEFT_CHRT = "SELECT count(*) FROM upd_income_lines WHERE nm_id IS NOT NULL AND chrt_id IS NULL"

# приходы вне склада WB по каналам: розница и не распределено
CHANNEL_SUMMARY = """
SELECT COALESCE(t.channel, u.default_channel, 'wb') AS ch,
       string_agg(DISTINCT u.number, ', ' ORDER BY u.number) AS upds,
       SUM(t.upd_qty) AS qty
FROM inventories.upd_income t
LEFT JOIN inventories.upd_documents u ON u.id = t.upd_document_id
WHERE COALESCE(t.channel, u.default_channel, 'wb') <> 'wb'
GROUP BY 1 ORDER BY 1
"""


def connect_db():
    return psycopg.connect(
        dbname=os.getenv("DB_NAME"),  # DB_NAME
        user=os.getenv("DB_USER"),  # DB_USER
        password=os.getenv("DB_PASSWORD"),  # DB_PASSWORD
        host=os.getenv("DB_HOST", "localhost"),  # DB_HOST
        port=os.getenv("DB_PORT", "5432"),  # DB_PORT
        connect_timeout=10,
    )
    
FIND_KEY = """
CREATE OR REPLACE TABLE inventories.stock_key AS

WITH upd AS (
    SELECT
        upd_sa_name,
        trim(left(upd_sa_name, 10)) AS prefix,
        trim(left(upd_sa_name, 9)) AS prefix9
    FROM inventories.upd_income
),

exact AS (
    -- есть карточка с точно таким артикулом — берём только её (короткие артикулы не цепляют чужие карточки)
    SELECT DISTINCT t.upd_sa_name
    FROM upd t
    JOIN inventories.wb_product p ON p.sa_name = trim(t.upd_sa_name)
),

matched AS (
    SELECT
        t.upd_sa_name,
        list(distinct p.sa_name ORDER BY p.sa_name) AS sa_names
    FROM upd t
    -- подзапрос в условии LEFT JOIN DuckDB не поддерживает — присоединяем заранее
    LEFT JOIN exact e
        ON e.upd_sa_name = t.upd_sa_name
    LEFT JOIN inventories.wb_product p
        ON CASE WHEN e.upd_sa_name IS NOT NULL THEN p.sa_name = trim(t.upd_sa_name)
                -- короткий артикул (меньше 9 знаков) без точной карточки не подбираем по началу:
                -- иначе он цепляет чужие карточки с тем же началом
                WHEN length(trim(t.upd_sa_name)) < 9 THEN FALSE
                ELSE starts_with(p.sa_name, t.prefix) OR starts_with(p.sa_name, '0' || t.prefix9) END
    GROUP BY t.upd_sa_name
)

SELECT
    upd_sa_name,
    sa_names,
    sa_names[1] AS stock_key
FROM matched;

"""


MAKE_USK = """
CREATE or replace table inventories.usk as
with b as (
SELECT
"upd_sa_name",
"stock_key",
unnest(sa_names) as sa_name
from inventories.stock_key
),
a as (select
sa_name,
list(DISTINCT stock_key order by stock_key)[1] as usk,
list(DISTINCT stock_key order by stock_key) as stock_keys,
list(DISTINCT upd_sa_name order by upd_sa_name) as upd_sa_names
from b
where stock_key is not null
group by sa_name
)
select 
a.sa_name,
p.card_id,
a.usk as usk_sa_name,
pa.card_id as usk,
a.upd_sa_names
from a
left join inventories.wb_product p on p.sa_name = a.sa_name
left join inventories.wb_product pa on pa.sa_name = a.usk;
"""


MAKE_UPD_USK = """ 
CREATE or replace table inventories.usk_upd as
SELECT DISTINCT
unnest(upd_sa_names) as upd_sa_name,
usk
from inventories.usk;
"""


MAKE_SALES_GL = """ 
create or replace table inventories.sales_gl as
with a as (
    select
        rrd_id,
        nm_id,
        date_from,
        oper,
        vat_rate,
        val
    from sales.sales_long
    where field = 'retail_price'
    and sop_name not like '%оррекция%'
),

dt_rows as (
    select
        *,
        row_number() over (
            partition by nm_id, val
            order by date_from, rrd_id
        ) as rn
    from a
    where oper = 'dt'
),

cr_rows as (
    select
        *,
        row_number() over (
            partition by nm_id, val
            order by date_from, rrd_id
        ) as rn
    from a
    where oper = 'cr'
),

matched as (
    select
        d.rrd_id
    from dt_rows d
    join cr_rows c
        on d.nm_id = c.nm_id
       and d.val = c.val
       and d.rn = c.rn
)

select
    t.rrd_id,
    t.nm_id,
    COALESCE(u.usk,t.nm_id) as usk,
    t.date_from,
    t.vat_rate,
    0::bigint as dt,
    t.val::bigint as cr
from dt_rows t
left join inventories.usk u on u.card_id = t.nm_id
where rrd_id not in (
    select rrd_id
    from matched
);
"""


MAKE_INV_GL = """ 
CREATE OR REPLACE TABLE inventories.inv_gl AS
SELECT
    row_number() OVER (
        ORDER BY
            u.date,
            t.upd_document_id,
            t.nm_id,
            t.chrt_id
    ) AS id,

    u.date AS date_from,
    t.upd_document_id,
    t.nm_id AS usk,
    t.brand,
    t.chrt_id,    

    COALESCE(round(t.upd_price_vatless * 100, 0),0)::BIGINT AS dt,
    0::BIGINT AS cr,
    COALESCE(round(t.man_cost_per_unit * 100, 0),0)::BIGINT AS dt_man,
    0::BIGINT AS cr_man,
    0::bigint as cr_rev,
    0::bigint as rrd_id

FROM inventories.upd_income t
LEFT JOIN inventories.upd_documents u
    ON u.id = t.upd_document_id,
UNNEST(range(CAST(t.upd_qty AS BIGINT))) x(i)

WHERE t.nm_id IS NOT NULL
  -- склад WB: только строки канала «ВБ» (свой канал строки или канал по умолчанию УПД)
  AND COALESCE(t.channel, u.default_channel, 'wb') = 'wb';
"""

MAKE_PRE_WO = """ 
create or replace table inventories.pre_wo as
WITH params AS (
    SELECT max(date_from)::date AS stock_date
    FROM stocks.unpacked_stocks
),

-- флэтч запасов из последней даты
stocks_to_date AS (
    SELECT
        COALESCE(
            u.usk::BIGINT,
            t.nm_id::BIGINT
        ) AS usk,
        SUM(
            t.quantity
            + t.in_way_from_client
            + t.in_way_to_client
        ) AS stock_qty
    FROM stocks.unpacked_stocks t
    CROSS JOIN params p
    LEFT JOIN inventories.usk u
        ON u.card_id = t.nm_id
    WHERE t.date_from = p.stock_date
    GROUP BY COALESCE(
        u.usk::BIGINT,
        t.nm_id::BIGINT
    )
),

upd_stocks AS (
    SELECT
        t.usk::BIGINT AS usk,
        COUNT(t.dt) AS upd_qty
    FROM inventories.inv_gl t
    CROSS JOIN params p
    WHERE t.date_from <= p.stock_date
      AND t.dt <> 0
    GROUP BY t.usk::BIGINT
),

sales_wo AS (
    SELECT
        COALESCE(
            u.usk::BIGINT,
            t.nm_id::BIGINT
        ) AS usk,
        COUNT(t.cr) AS wo_qty
    FROM inventories.sales_gl t
    CROSS JOIN params p
    LEFT JOIN inventories.usk u
        ON u.card_id = t.nm_id
    WHERE t.cr <> 0
      AND t.date_from <= p.stock_date
    GROUP BY COALESCE(
        u.usk::BIGINT,
        t.nm_id::BIGINT
    )
),

sl_inv AS (
    SELECT
        COALESCE(
            i.usk::BIGINT,
            s.usk::BIGINT
        ) AS usk,
        i.upd_qty,
        COALESCE(s.wo_qty, 0) AS wo_qty
    FROM sales_wo s
    FULL OUTER JOIN upd_stocks i
        ON i.usk = s.usk
),

stocks_calc AS (
    SELECT
        COALESCE(
            i.usk::BIGINT,
            s.usk::BIGINT
        ) AS usk,
        COALESCE(i.upd_qty, 0) AS dt_qty,
        COALESCE(i.wo_qty, 0) AS cr_qty,
        COALESCE(i.upd_qty, 0)
            - COALESCE(i.wo_qty, 0) AS upd_residual,
        COALESCE(s.stock_qty, 0) AS stock_qty,
        COALESCE(i.upd_qty, 0)
            - COALESCE(i.wo_qty, 0)
            - COALESCE(s.stock_qty, 0) AS diff
    FROM sl_inv i
    FULL OUTER JOIN stocks_to_date s
        ON s.usk = i.usk
),

all_dt AS (
    SELECT
        usk::BIGINT AS usk,
        list(dt ORDER BY date_from) AS dt_list,
        list(dt_man ORDER BY date_from) AS dt_man_list,
        list(id ORDER BY date_from) AS id_list
    FROM inventories.inv_gl
    WHERE dt <> 0
    GROUP BY usk::BIGINT
),

all_sales AS (
    SELECT
        usk::BIGINT AS usk,
        list(date_from ORDER BY date_from, rrd_id) AS sales_dates,
        list(cr ORDER BY date_from, rrd_id) AS sales_cr,
        list(rrd_id ORDER BY date_from, rrd_id) AS rrd_ids,
        list(vat_rate ORDER BY date_from, rrd_id) AS vat_rates
    FROM inventories.sales_gl
    GROUP BY usk::BIGINT
)

SELECT
    t.usk,
    t.dt_qty::bigint as dt_qty,
    t.cr_qty::bigint as cr_qty,
    t.upd_residual::bigint as upd_residual,
    t.stock_qty::bigint as stock_qty,
    t.diff::bigint as diff,

    i.dt_list,
    i.id_list,

    -- до списания
    CASE
        WHEN t.diff > 0
        THEN list_slice(
            i.dt_list,
            1,
            t.diff::BIGINT
        )
        ELSE []
    END AS pre_wo,
    
    CASE
        WHEN t.diff > 0
        THEN list_slice(
            i.dt_man_list,
            1,
            t.diff::BIGINT
        )
        ELSE []
    END AS pre_man_wo,

    CASE
        WHEN t.diff > 0
        THEN list_slice(
            i.id_list,
            1,
            t.diff::BIGINT
        )
        ELSE []
    END AS pre_wo_id,

    -- после списания
    CASE
        WHEN t.diff > 0
        THEN list_slice(
            i.dt_list,
            t.diff::BIGINT + 1,
            array_length(i.dt_list)
        )
        ELSE i.dt_list
    END AS adjust_wo,
    
    CASE
        WHEN t.diff > 0
        THEN list_slice(
            i.dt_man_list,
            t.diff::BIGINT + 1,
            array_length(i.dt_man_list)
        )
        ELSE i.dt_man_list
    END AS adjust_man_wo,

    CASE
        WHEN t.diff > 0
        THEN list_slice(
            i.id_list,
            t.diff::BIGINT + 1,
            array_length(i.id_list)
        )
        ELSE i.id_list
    END AS adjust_wo_id,

    s.sales_dates,
    s.sales_cr,
    s.rrd_ids,
    s.vat_rates

FROM stocks_calc t
LEFT JOIN all_dt i
    ON i.usk = t.usk
LEFT JOIN all_sales s
    ON s.usk = t.usk;

"""


MAKE_WRITE_OFF = """ 
create or replace table inventories.write_off as
WITH sales AS (
    SELECT
        usk,
        list(date_from ORDER BY date_from, rrd_id) AS sales_dates,
        list(cr ORDER BY date_from, rrd_id) AS sales_cr,
        list(rrd_id ORDER BY date_from, rrd_id) AS rrd_ids,
        list(vat_rate ORDER BY date_from, rrd_id) as vat_rates
    FROM inventories.sales_gl
    GROUP BY usk
),

inv AS (
    SELECT
        usk,
        list(id ORDER BY date_from, id) AS inv_ids,
        list(date_from ORDER BY date_from, id) AS inv_dates,
        list(dt ORDER BY date_from, id) AS inv_dt
    FROM inventories.inv_gl
    WHERE usk IS NOT NULL
    GROUP BY usk
)

SELECT
    coalesce(i.usk, s.usk) AS usk,

    i.inv_ids,
    i.inv_dates,
    i.inv_dt,

    s.sales_dates,
    s.sales_cr,
    s.rrd_ids,
    s.vat_rates,

    case
        when s.sales_dates is null then 0
        else len(s.sales_dates)
    end as sales_qty,

    case
        when i.inv_ids is null then 0
        else len(i.inv_ids)
    end as inv_qty

FROM inv i
FULL OUTER JOIN sales s
    ON i.usk = s.usk;
"""

MAKE_FINAL_GL = """ 
CREATE OR REPLACE TABLE inventories.inv_gl_final AS
WITH a AS (
    SELECT
        x.usk,

        list_resize(
            CASE
                WHEN x.dt_qty > x.cr_qty
                THEN list_slice(x.adjust_wo_id, 1, x.cr_qty)
                ELSE x.adjust_wo_id
            END,
            x.cr_qty
        ) AS inv_ids,

        list_resize(
            CASE
                WHEN x.dt_qty > x.cr_qty
                THEN list_slice(x.adjust_wo, 1, x.cr_qty)
                ELSE x.adjust_wo
            END,
            x.cr_qty,
            0
        ) AS inv_dt,
        
        list_resize(
            CASE
                WHEN x.dt_qty > x.cr_qty
                THEN list_slice(x.adjust_man_wo, 1, x.cr_qty)
                ELSE x.adjust_man_wo
            END,
            x.cr_qty,
            0
        ) AS inv_man_dt

    FROM (
        SELECT
            usk,
            len(adjust_wo) AS dt_qty,
            coalesce(len(sales_cr), 0) AS cr_qty,
            adjust_wo,
            adjust_man_wo,
            adjust_wo_id
        FROM inventories.pre_wo
    ) x
),

cut AS (
    SELECT
        t.usk,
        a.inv_ids,
        a.inv_dt,
        a.inv_man_dt,
        t.sales_dates,
        t.sales_cr,
        t.rrd_ids,
        t.vat_rates
    FROM inventories.pre_wo t
    LEFT JOIN a
        ON a.usk = t.usk
),

fifo AS (
    SELECT
        usk,
        unnest(inv_ids) AS id,
        unnest(sales_dates) AS date_from,
        0::BIGINT AS dt,
        unnest(inv_dt) AS cr,
        0::BIGINT AS dt_man,
        unnest(inv_man_dt) AS cr_man,
        unnest(sales_cr) AS cr_rev,
        unnest(vat_rates) AS vat_rate,
        unnest(rrd_ids) AS rrd_id
    FROM cut
),

pre_sales_wo AS (
    SELECT
        usk,
        '2023-12-31'::DATE AS date_from,
        unnest(pre_wo_id) AS id,
        unnest(pre_wo) AS cr,
        unnest(pre_man_wo) AS cr_man,
    FROM inventories.pre_wo
)

SELECT
    usk,
    'Приход' AS oper,
    id AS item_id,
    date_from,
    upd_document_id,
    dt,
    cr,
    dt_man,
    cr_man,
    cr_rev,
    0 AS vat_rate,
    rrd_id
FROM inventories.inv_gl

UNION ALL

SELECT
    t.usk,
    'Списание на 2023 год' AS oper,
    t.id AS item_id,
    t.date_from,
    u.upd_document_id,
    0 AS dt,
    coalesce(t.cr, 0) AS cr,
    0 AS dt_man,
    coalesce(t.cr_man, 0) AS cr_man,
    0 AS cr_rev,
    0 AS vat_rate,
    NULL AS rrd_id
FROM pre_sales_wo t
LEFT JOIN inventories.inv_gl u
    ON u.id = t.id

UNION ALL

SELECT
    t.usk,
    'Списание' AS oper,
    t.id AS item_id,
    t.date_from,
    u.upd_document_id,
    0 AS dt,
    coalesce(t.cr, 0) AS cr,
    0 AS dt_man,
    coalesce(t.cr_man, 0) AS cr_man,
    t.cr_rev,
    coalesce(t.vat_rate, 0) AS vat_rate,
    t.rrd_id
FROM fifo t
LEFT JOIN inventories.inv_gl u
    ON u.id = t.id;


"""


MAKE_GL_MAIN = """
CREATE OR REPLACE TABLE inventories.gl_main AS
WITH x AS (
    SELECT
        usk,
        sales_dates,
        sales_cr,
        vat_rates,
        rrd_ids,
        list_resize(
            inv_ids,
            sales_qty,
            0
        ) AS inv_ids,
        list_resize(
            inv_dt,
            sales_qty,
            0
        ) AS inv_dt
    FROM inventories.write_off
    WHERE sales_qty > 0
)
SELECT
    usk,
    unnest(inv_ids) AS inv_id,
    unnest(inv_dt) AS cr,
    unnest(sales_dates)
        AS sales_date,
    coalesce(
        unnest(vat_rates),
        0
    ) AS vat_rate,
    unnest(sales_cr)
        AS cr_rev,
    unnest(rrd_ids)
        AS rrd_id
FROM x;
"""


def update_usk_table(df:pd.DataFrame):
    pass


class Command(BaseCommand):
    help = "THIS IS THE INVENTORIES ETL"
    def _prepare_df(self, queryset, model):
        df = pd.DataFrame.from_records(queryset.values())
        # DecimalField -> float
        decimal_fields = [
            field.name
            for field in model._meta.fields
            if isinstance(field, models.DecimalField)
        ]
        for col in decimal_fields:
            if col in df.columns:
                df[col] = df[col].astype(float)
        return df
    def handle(self, *args, **options):
        db_path = os.getenv("DUCKDB_PATH")
        try:
            with get_duckdb_conn_with_opt() as con:
                
                was_no_keys = 0
                was_no_costs = 0
                try:
                    was_keys = con.execute(
                        """ 
                        select count(*)
                        from (
                        select 
                        t.card_id,
                        u.usk
                        from inventories.wb_product t
                        left join inventories.usk u on u.card_id = t.card_id
                        where u.usk is null
                        )
                        """
                    ).fetchone()[0]
                    
                    was_sales_wo_costs = con.execute("select sum(sales_qty) from inventories.write_off where inv_qty = 0").fetchone()[0]
                    
                    was_no_keys = was_keys
                    was_no_costs = was_sales_wo_costs
                
                except:
                    self.stdout.write(
                    self.style.NOTICE("Пока таблицы не созданы")
                )
                
                self.stdout.write(
                    self.style.NOTICE("Получаем обновленные данные из карточек и УПЛ")
                )
                
                product_df = self._prepare_df(
                    WbProduct.objects.all(),
                    WbProduct
                )
                income_lines_df = self._prepare_df(
                    UPDData.objects.all(),
                    UPDData
                )
                upd_documets_df = self._prepare_df(
                    UpdDocument.objects.all(),
                    UpdDocument
                )
                con.execute("""
                    CREATE SCHEMA IF NOT EXISTS inventories
                """)
                
                self.stdout.write(
                    self.style.SUCCESS("Данные получены")
                )
                self.stdout.write(
                    self.style.NOTICE("Записываем временные данные из моделей")
                )

                con.execute("""
                    CREATE OR REPLACE TABLE inventories.wb_product
                    AS SELECT * FROM product_df
                """)

                con.execute("""
                    CREATE OR REPLACE TABLE inventories.upd_income
                    AS SELECT * REPLACE (
                        -- упаковка (коробка) -> штуки WB: количество × N, цены ÷ N
                        upd_qty * coalesce(pack_qty, 1) AS upd_qty,
                        upd_price_vatless / coalesce(pack_qty, 1) AS upd_price_vatless,
                        man_cost_per_unit / coalesce(pack_qty, 1) AS man_cost_per_unit
                    ) FROM income_lines_df
                """)
                
                con.execute("""
                    CREATE OR REPLACE TABLE inventories.upd_documents
                    AS SELECT * FROM upd_documets_df
                """)
                
                self.stdout.write(
                    self.style.SUCCESS("Созданы таблицы inventories.upd_income и inventories.wb_product")                    
                )
                
                self.stdout.write(
                    self.style.NOTICE("Расчитываем складские ключи для артиклей УПД - это может занять нескольно минут")
                )
                con.execute(FIND_KEY)
                self.stdout.write(
                    self.style.SUCCESS("Расчет ключей завершен")                    
                )
                
                self.stdout.write(
                    self.style.NOTICE("Импортируем ключи в базу данных и обновляем таблицы")
                )
                con.execute(MAKE_USK)
                con.execute(MAKE_UPD_USK)        
                
                with connection.cursor() as cursor:

                    cursor.execute("""
                        TRUNCATE TABLE
                            cards_usk,
                            cards_uskupd
                        RESTART IDENTITY
                    """)
                
                with transaction.atomic():

                    # очищаем
                    USK.objects.all().delete()
                    UskUpd.objects.all().delete()

                    # вытаскиваем из duckdb
                    usk_df = con.execute("""
                        SELECT
                            sa_name,
                            card_id,
                            usk_sa_name,
                            usk,
                            upd_sa_names
                        FROM inventories.usk
                    """).df()
                    
                    usk_df["upd_sa_names"] = usk_df["upd_sa_names"].apply(
                        lambda x: x.tolist()
                        if isinstance(x, np.ndarray)
                        else x
                    )

                    upd_usk_df = con.execute("""
                        SELECT
                            upd_sa_name,
                            usk
                        FROM inventories.usk_upd
                    """).df()

                    # bulk insert
                    USK.objects.bulk_create(
                        [
                            USK(
                                sa_name=row.sa_name,
                                card_id=row.card_id,
                                usk_sa_name=row.usk_sa_name,
                                usk=row.usk,
                                upd_sa_names=row.upd_sa_names,
                            )
                            for row in usk_df.itertuples(index=False)
                        ],
                        batch_size=5000,
                    )

                    UskUpd.objects.bulk_create(
                        [
                            UskUpd(
                                upd_sa_name=row.upd_sa_name,
                                usk=row.usk,
                            )
                            for row in upd_usk_df.itertuples(index=False)
                        ],
                        batch_size=5000,
                    )

                self.stdout.write(
                    self.style.SUCCESS("Ключи созданы")                    
                )
                self.stdout.write(
                    self.style.NOTICE("Обновляем таблицу UPD_income_lines")
                )
                
                with connection.cursor() as cursor:

                    cursor.execute("""
                        UPDATE upd_income_lines u
                        SET nm_id = m.usk
                        FROM cards_uskupd m
                        WHERE u.upd_sa_name = m.upd_sa_name
                    """)
                
                con.execute(
                    """ 
                    UPDATE inventories.upd_income u
                    SET nm_id = m.usk
                    FROM inventories.usk_upd m
                    WHERE u.upd_sa_name = m.upd_sa_name 
                    """
                )
                
                self.stdout.write(
                    self.style.SUCCESS("USK обновлены для всех приходов по УПД")                    
                )  

                self.stdout.write(
                    self.style.NOTICE("Подставляем размеры WB (chrt_id) по размеру из УПД")
                )
                with connection.cursor() as cursor:
                    cursor.execute(FILL_CHRT)
                    filled = cursor.rowcount
                    cursor.execute(LEFT_CHRT)
                    left = cursor.fetchone()[0]
                con.execute("""
                    UPDATE inventories.upd_income u
                    SET chrt_id = p.chrt_id
                    FROM pg.public.upd_income_lines p
                    WHERE p.id = u.id AND u.chrt_id IS NULL AND p.chrt_id IS NOT NULL
                """)
                self.stdout.write(
                    self.style.SUCCESS(f"Размеры подставлены: {filled} строк; без размера осталось {left}")
                )
                
                self.stdout.write(
                    self.style.NOTICE("Делаем таблицы для списаний продаж")                    
                )
                for ch, upds, qty in con.execute(CHANNEL_SUMMARY).fetchall():
                    label = {"retail": "Розница", "none": "Не распределено"}.get(ch, ch)
                    self.stdout.write(
                        self.style.WARNING(f"Не в складе WB — {label}: {qty:,.0f} шт (УПД: {upds})")
                    )
                con.execute(MAKE_SALES_GL)
                con.execute(MAKE_INV_GL)
                con.execute(MAKE_PRE_WO)
                # con.execute(MAKE_WRITE_OFF)                
                # con.execute(MAKE_GL_MAIN)
                con.execute(MAKE_FINAL_GL)
                
                con.execute("""
                    DROP TABLE IF EXISTS pg.gl.inv_gl_final
                """)

                con.execute("""
                    CREATE TABLE pg.gl.inv_gl_final AS
                    SELECT *
                    FROM inventories.inv_gl_final
                """)
                    
                
                self.stdout.write(
                    self.style.SUCCESS("Основные таблицы inventorie.gl_main, inventorie.write_off и inventorie.inv_gl_final созданы")                    
                )
                now_keys = con.execute(
                        """ 
                        select count(*)
                        from (
                        select 
                        t.card_id,
                        u.usk
                        from inventories.wb_product t
                        left join inventories.usk u on u.card_id = t.card_id
                        where u.usk is null
                        )
                        """
                    ).fetchone()[0]
                
                self.stdout.write(
                    self.style.WARNING(f"Не было ключей {was_no_keys} / стало ключей {now_keys}")                    
                )      
                
                now_no_costs = con.execute("select sum(sales_qty) from inventories.write_off where inv_qty = 0").fetchone()[0]
                
                self.stdout.write(
                    self.style.WARNING(f"Не было себестоимости для  {was_no_costs} продаж / стало  {now_no_costs}")                    
                )   
        
        except Exception as e:
            raise CommandError(f"DuckDB error: {e}")
        
        
        
        
        