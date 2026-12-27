# sales/am_dwh/sync.py
"""Оперативные данные Армении: хранилище TrendSetter DWH (схема bi) → ts_db, схема am_dwh.

full=True  — все таблицы заново (ночью, вне часов работы магазина);
full=False — только изменившиеся чеки, возвраты и оплаты (днём), остальное не трогаем.
После загрузки витрины mart_* пересобираются из локальных таблиц.
"""
from __future__ import annotations

import json
import os
import time

SCHEMA = "am_dwh"
COST_TYPE = os.getenv("AM_DWH_COST_TYPE", "Цена1")               # вид цены 1С с себестоимостью
RETAIL_TYPE = os.getenv("AM_DWH_RETAIL_TYPE", "Розничная цена")  # розничная цена на полке
OVERLAP = "1 hour"           # запас на задержку обмена при дозагрузке

# имя → (колонки, запрос к хранилищу, группа документа, ключ документа)
# группа: None — справочник/срез, грузится только целиком; иначе — дозагрузка по updated_at шапки
T = {
    "store": ("id uuid, name text, store_type text, timezone text, is_deleted boolean, updated_at timestamptz",
              "SELECT id, name, store_type, timezone, is_deleted, updated_at FROM bi.store", None, None),
    "product": ("id uuid, article text, name text, brand text, manufacturer text, country text, color text, "
                "division text, gender text, gender_plus text, tg text, tg_plus text, category text, "
                "product_category text, collection text, item_kind text, is_deleted boolean, updated_at timestamptz",
                "SELECT id, article, name, brand, manufacturer, country, color, division, gender, gender_plus, tg, "
                "tg_plus, category, product_category, collection, item_kind, is_deleted, updated_at FROM bi.product",
                None, None),
    "size": ("id uuid, product_id uuid, name text, is_deleted boolean",
             "SELECT id, product_id, name, is_deleted FROM bi.size", None, None),
    "employee": ("id uuid, name text, department text, is_deleted boolean",
                 "SELECT id, name, department, is_deleted FROM bi.employee", None, None),
    "customer": ("id uuid, registered_at date, gender text, birth_year smallint, is_deleted boolean",
                 "SELECT id, registered_at, gender, birth_year, is_deleted FROM bi.customer", None, None),
    "price": ("product_id uuid, size_id uuid, price_type text, currency_code text, price numeric, "
              "valid_from timestamptz, valid_to timestamptz",
              "SELECT product_id, size_id, price_type, currency_code, price, valid_from, valid_to FROM bi.price "
              f"WHERE price_type IN ('{COST_TYPE}', '{RETAIL_TYPE}')", None, None),
    "stock_current": ("store_id uuid, product_id uuid, size_id uuid, on_hand numeric, reserved numeric, since date, "
                      "updated_at timestamptz",
                      "SELECT store_id, product_id, size_id, on_hand, reserved, since, updated_at "
                      "FROM bi.stock_current", None, None),
    "receipt": ("id uuid, number text, issued_at timestamptz, issued_at_local timestamp, store_id uuid, "
                "cashier_id uuid, customer_id uuid, loyalty_card_id uuid, amount numeric, status text, "
                "is_active boolean, updated_at timestamptz",
                "SELECT id, number, issued_at, issued_at_local, store_id, cashier_id, customer_id, loyalty_card_id, "
                "amount, status, is_active, updated_at FROM bi.receipt", "receipt", "id"),
    "receipt_line": ("receipt_id uuid, line_no integer, issued_at timestamptz, issued_at_local timestamp, "
                     "store_id uuid, product_id uuid, size_id uuid, quantity numeric, price numeric, amount numeric, "
                     "auto_discount numeric, manual_discount numeric, bonus_spent numeric, bonus_accrued numeric, "
                     "seller_id uuid, is_active boolean, updated_at timestamptz",
                     "SELECT receipt_id, line_no, issued_at, issued_at_local, store_id, product_id, size_id, quantity, "
                     "price, amount, auto_discount, manual_discount, bonus_spent, bonus_accrued, seller_id, "
                     "is_active, updated_at FROM bi.receipt_line", "receipt", "receipt_id"),
    "receipt_payment": ("receipt_id uuid, line_no integer, method text, method_name text, amount numeric, "
                        "is_active boolean, updated_at timestamptz",
                        "SELECT receipt_id, line_no, method, method_name, amount, is_active, updated_at "
                        "FROM bi.receipt_payment", "receipt", "receipt_id"),
    "receipt_return": ("id uuid, number text, issued_at timestamptz, issued_at_local timestamp, "
                       "original_receipt_id uuid, store_id uuid, cashier_id uuid, customer_id uuid, "
                       "loyalty_card_id uuid, amount numeric, bonus_returned numeric, is_active boolean, "
                       "updated_at timestamptz",
                       "SELECT id, number, issued_at, issued_at_local, original_receipt_id, store_id, cashier_id, "
                       "customer_id, loyalty_card_id, amount, bonus_returned, is_active, updated_at "
                       "FROM bi.receipt_return", "receipt_return", "id"),
    "receipt_return_line": ("return_id uuid, line_no integer, issued_at timestamptz, issued_at_local timestamp, "
                            "store_id uuid, original_receipt_id uuid, original_line_no integer, product_id uuid, "
                            "size_id uuid, quantity numeric, price numeric, amount numeric, is_active boolean, "
                            "updated_at timestamptz",
                            "SELECT return_id, line_no, issued_at, issued_at_local, store_id, original_receipt_id, "
                            "original_line_no, product_id, size_id, quantity, price, amount, is_active, updated_at "
                            "FROM bi.receipt_return_line", "receipt_return", "return_id"),
}

INDEXES = [
    "CREATE INDEX IF NOT EXISTS am_price_lookup ON am_dwh.price (product_id, price_type, valid_from)",
    "CREATE INDEX IF NOT EXISTS am_receipt_id ON am_dwh.receipt (id)",
    "CREATE INDEX IF NOT EXISTS am_receipt_line_doc ON am_dwh.receipt_line (receipt_id, line_no)",
    "CREATE INDEX IF NOT EXISTS am_receipt_payment_doc ON am_dwh.receipt_payment (receipt_id)",
    "CREATE INDEX IF NOT EXISTS am_return_id ON am_dwh.receipt_return (id)",
    "CREATE INDEX IF NOT EXISTS am_return_line_doc ON am_dwh.receipt_return_line (return_id)",
]

LOG_DDL = """
CREATE TABLE IF NOT EXISTS am_dwh.sync_log (
    id bigserial PRIMARY KEY, started_at timestamptz NOT NULL, finished_at timestamptz, mode text, ok boolean,
    message text, rows jsonb, last_package timestamptz, data_to timestamp)
"""


SNAP_DDL = [
    """CREATE TABLE IF NOT EXISTS am_dwh.stock_daily (
        id bigserial PRIMARY KEY, d date NOT NULL, store text, article text, name text, brand text, tg text,
        collection text, category text, on_hand numeric, cost_unit numeric, retail_price numeric, rate_rub numeric)""",
    "CREATE INDEX IF NOT EXISTS am_stock_daily_d ON am_dwh.stock_daily (d)",
]

# снимок остатков на конец вчерашнего дня (Ереван): ночная загрузка идёт после последнего пакета из 1С
SNAPSHOT = [
    "DELETE FROM am_dwh.stock_daily WHERE d = (now() AT TIME ZONE 'Asia/Yerevan')::date - 1",
    """INSERT INTO am_dwh.stock_daily (d, store, article, name, brand, tg, collection, category, on_hand, cost_unit,
                                       retail_price, rate_rub)
    SELECT (now() AT TIME ZONE 'Asia/Yerevan')::date - 1, store, article, max(name), max(brand), max(tg),
           max(collection), max(category), sum(on_hand),
           round(sum(on_hand * cost_unit) / NULLIF(sum(on_hand) FILTER (WHERE cost_unit IS NOT NULL), 0), 2),
           max(retail_price), max(rate_rub)
    FROM am_dwh.mart_stock WHERE on_hand <> 0
    GROUP BY store, article""",
]


def ddl() -> list[str]:
    out = [f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}", LOG_DDL, *SNAP_DDL]
    out += [f"CREATE TABLE IF NOT EXISTS {SCHEMA}.{n} ({cols})" for n, (cols, *_r) in T.items()]
    return out + INDEXES


def cols_of(name: str) -> str:
    return ", ".join(c.strip().split(" ")[0] for c in T[name][0].split(","))


# ── витрины ─────────────────────────────────────────────────────────────────

FX = """
CREATE TEMP TABLE _fx ON COMMIT DROP AS
WITH days AS (
    SELECT generate_series(
        LEAST((SELECT min(issued_at_local)::date FROM am_dwh.receipt),
              (SELECT min(issued_at_local)::date FROM am_dwh.receipt_return), current_date),
        current_date, interval '1 day')::date AS d
), curs AS (
    SELECT DISTINCT currency_code AS cur FROM am_dwh.price WHERE currency_code IS NOT NULL
    UNION SELECT 'AMD'
)
SELECT d, cur,
       CASE WHEN cur = 'RUB' THEN 1 ELSE COALESCE(
           (SELECT r.rate FROM public.macro_currencyrate r
             WHERE r.currency = cur AND r.base_currency = 'RUB' AND r.date <= d ORDER BY r.date DESC LIMIT 1),
           (SELECT r.rate FROM public.macro_currencyrate r
             WHERE r.currency = cur AND r.base_currency = 'RUB' AND r.date > d ORDER BY r.date LIMIT 1))
       END::numeric AS rate
FROM days CROSS JOIN curs
"""

LINES = """
CREATE TEMP TABLE _lines ON COMMIT DROP AS
SELECT 'sale'::text AS kind, r.id AS doc_id, r.number AS doc_number, l.line_no, l.issued_at,
       l.issued_at_local AS ts, l.store_id, l.product_id, l.size_id, l.quantity AS qty, l.price, l.amount,
       COALESCE(l.auto_discount, 0) AS disc_auto, COALESCE(l.manual_discount, 0) AS disc_manual,
       COALESCE(l.bonus_spent, 0) AS bonus_spent, l.seller_id, r.customer_id,
       r.loyalty_card_id IS NOT NULL AS loyal
FROM am_dwh.receipt_line l
JOIN am_dwh.receipt r ON r.id = l.receipt_id
WHERE r.is_active AND l.is_active
UNION ALL
SELECT 'return', rr.id, rr.number, l.line_no, l.issued_at, l.issued_at_local, l.store_id, l.product_id, l.size_id,
       l.quantity, l.price, l.amount, 0, 0, 0, ol.seller_id, rr.customer_id, rr.loyalty_card_id IS NOT NULL
FROM am_dwh.receipt_return_line l
JOIN am_dwh.receipt_return rr ON rr.id = l.return_id
LEFT JOIN am_dwh.receipt_line ol ON ol.receipt_id = l.original_receipt_id AND ol.line_no = l.original_line_no
WHERE rr.is_active AND l.is_active
"""

# себестоимость единицы: «Цена1» на момент чека (своя для размера важнее общей на артикул);
# если на эту дату цены нет — ближайшая по времени
SALES = f"""
CREATE TABLE am_dwh.mart_sales_new AS
SELECT row_number() OVER (ORDER BY x.ts, x.doc_number, x.line_no)::bigint AS id,
       x.kind, x.doc_id, x.doc_number, x.line_no, x.ts, x.ts::date AS d,
       x.store_id, st.name AS store, x.product_id, x.size_id, p.article, sz.name AS size, p.name,
       p.brand, p.tg, p.tg_plus, p.division, p.gender, p.gender_plus, p.category, p.product_category,
       p.collection, p.country, p.color, p.item_kind,
       x.qty, x.price, round(x.price * x.qty, 2) AS gross, x.amount,
       x.disc_auto, x.disc_manual, x.bonus_spent,
       round(CASE WHEN c.cur = 'AMD' THEN c.unit * x.qty
                  ELSE c.unit * x.qty * fc.rate / NULLIF(fa.rate, 0) END, 2) AS cost,
       c.src AS cost_src, e.name AS seller, x.customer_id, x.loyal, fa.rate AS rate_rub
FROM _lines x
LEFT JOIN am_dwh.store st ON st.id = x.store_id
LEFT JOIN am_dwh.product p ON p.id = x.product_id
LEFT JOIN am_dwh.size sz ON sz.id = x.size_id
LEFT JOIN am_dwh.employee e ON e.id = x.seller_id
LEFT JOIN LATERAL (
    SELECT pr.price AS unit, COALESCE(pr.currency_code, 'AMD') AS cur
    FROM am_dwh.price pr
    WHERE pr.price_type = '{COST_TYPE}' AND pr.product_id = x.product_id
      AND (pr.size_id = x.size_id OR pr.size_id IS NULL)
      AND pr.valid_from <= x.issued_at AND (pr.valid_to IS NULL OR pr.valid_to > x.issued_at)
    ORDER BY pr.size_id IS NULL, pr.valid_from DESC LIMIT 1) c0 ON true
LEFT JOIN LATERAL (
    SELECT pr.price AS unit, COALESCE(pr.currency_code, 'AMD') AS cur
    FROM am_dwh.price pr
    WHERE c0.unit IS NULL AND pr.price_type = '{COST_TYPE}' AND pr.product_id = x.product_id
      AND (pr.size_id = x.size_id OR pr.size_id IS NULL)
    ORDER BY pr.size_id IS NULL, abs(extract(epoch FROM pr.valid_from - x.issued_at)) LIMIT 1) c1 ON true
CROSS JOIN LATERAL (
    SELECT COALESCE(c0.unit, c1.unit) AS unit, COALESCE(c0.cur, c1.cur) AS cur,
           CASE WHEN c0.unit IS NOT NULL THEN 'date' WHEN c1.unit IS NOT NULL THEN 'nearest' END AS src) c
LEFT JOIN _fx fa ON fa.d = x.ts::date AND fa.cur = 'AMD'
LEFT JOIN _fx fc ON fc.d = x.ts::date AND fc.cur = c.cur
"""

NOSIZE = "'00000000-0000-0000-0000-000000000000'::uuid"

# остатки на последний срез + продажи за 28/90 дней до последнего дня продаж;
# в витрине и то, чего нет в наличии, но что продавалось за 90 дней
STOCK = f"""
CREATE TABLE am_dwh.mart_stock_new AS
WITH a AS (SELECT COALESCE(max(d), current_date) AS a FROM am_dwh.mart_sales_new),
m AS (
    SELECT store_id, product_id, COALESCE(size_id, {NOSIZE}) AS sk,
           sum(CASE WHEN kind = 'sale' THEN qty ELSE -qty END) FILTER (WHERE d > a.a - 28) AS sold_28,
           sum(CASE WHEN kind = 'sale' THEN qty ELSE -qty END) FILTER (WHERE d > a.a - 90) AS sold_90,
           sum(CASE WHEN kind = 'sale' THEN amount ELSE -amount END) FILTER (WHERE d > a.a - 90) AS rev_90,
           max(d) FILTER (WHERE kind = 'sale') AS last_sale
    FROM am_dwh.mart_sales_new, a
    GROUP BY 1, 2, 3
),
s AS (
    SELECT store_id, product_id, COALESCE(size_id, {NOSIZE}) AS sk, sum(on_hand) AS on_hand,
           sum(reserved) AS reserved, min(since) AS since
    FROM am_dwh.stock_current GROUP BY 1, 2, 3
),
k AS (
    SELECT COALESCE(s.store_id, m.store_id) AS store_id, COALESCE(s.product_id, m.product_id) AS product_id,
           NULLIF(COALESCE(s.sk, m.sk), {NOSIZE}) AS size_id,
           COALESCE(s.on_hand, 0) AS on_hand, COALESCE(s.reserved, 0) AS reserved, s.since,
           COALESCE(m.sold_28, 0) AS sold_28, COALESCE(m.sold_90, 0) AS sold_90,
           COALESCE(m.rev_90, 0) AS rev_90, m.last_sale
    FROM s FULL JOIN m ON m.store_id = s.store_id AND m.product_id = s.product_id AND m.sk = s.sk
    WHERE COALESCE(s.on_hand, 0) <> 0 OR COALESCE(m.sold_90, 0) <> 0
)
SELECT row_number() OVER (ORDER BY st.name, p.article, sz.name)::bigint AS id,
       k.store_id, st.name AS store, st.store_type, k.product_id, k.size_id, p.article, sz.name AS size, p.name,
       p.brand, p.tg, p.tg_plus, p.division, p.gender, p.gender_plus, p.category, p.product_category,
       p.collection, p.country, p.color, p.item_kind,
       k.on_hand, k.reserved, k.since, k.sold_28, k.sold_90, k.rev_90, k.last_sale,
       rp.price AS retail_price,
       round(CASE WHEN cp.cur = 'AMD' THEN cp.unit ELSE cp.unit * fc.rate / NULLIF(fa.rate, 0) END, 2) AS cost_unit,
       fa.rate AS rate_rub, (SELECT a FROM a) AS sales_to
FROM k
LEFT JOIN am_dwh.store st ON st.id = k.store_id
LEFT JOIN am_dwh.product p ON p.id = k.product_id
LEFT JOIN am_dwh.size sz ON sz.id = k.size_id
LEFT JOIN LATERAL (
    SELECT pr.price FROM am_dwh.price pr
    WHERE pr.price_type = '{RETAIL_TYPE}' AND pr.product_id = k.product_id
      AND (pr.size_id = k.size_id OR pr.size_id IS NULL)
      AND pr.valid_from <= now() AND (pr.valid_to IS NULL OR pr.valid_to > now())
    ORDER BY pr.size_id IS NULL, pr.valid_from DESC LIMIT 1) rp ON true
LEFT JOIN LATERAL (
    SELECT pr.price AS unit, COALESCE(pr.currency_code, 'AMD') AS cur FROM am_dwh.price pr
    WHERE pr.price_type = '{COST_TYPE}' AND pr.product_id = k.product_id
      AND (pr.size_id = k.size_id OR pr.size_id IS NULL)
    ORDER BY pr.size_id IS NULL, (pr.valid_to IS NULL) DESC, pr.valid_from DESC LIMIT 1) cp ON true
LEFT JOIN _fx fa ON fa.d = current_date AND fa.cur = 'AMD'
LEFT JOIN _fx fc ON fc.d = current_date AND fc.cur = cp.cur
"""

PAYMENTS = """
CREATE TABLE am_dwh.mart_payments_new AS
SELECT row_number() OVER (ORDER BY r.issued_at_local::date, p.method)::bigint AS id,
       r.issued_at_local::date AS d, r.store_id, st.name AS store, p.method,
       COALESCE(NULLIF(max(p.method_name), ''), p.method) AS method_name,
       sum(p.amount) AS amount, count(DISTINCT r.id) AS checks, max(fx.rate) AS rate_rub
FROM am_dwh.receipt_payment p
JOIN am_dwh.receipt r ON r.id = p.receipt_id
LEFT JOIN am_dwh.store st ON st.id = r.store_id
LEFT JOIN _fx fx ON fx.d = r.issued_at_local::date AND fx.cur = 'AMD'
WHERE r.is_active AND p.is_active
GROUP BY r.issued_at_local::date, r.store_id, st.name, p.method
"""

MARTS = ("mart_sales", "mart_stock", "mart_payments")


def mart_sql() -> list[str]:
    out = [FX, LINES, "ANALYZE am_dwh.price", SALES, STOCK, PAYMENTS]
    for m in MARTS:
        out += [f"DROP TABLE IF EXISTS am_dwh.{m}", f"ALTER TABLE am_dwh.{m}_new RENAME TO {m}"]
    return out


# ── загрузка ────────────────────────────────────────────────────────────────

def _src_connect():
    import psycopg
    need = ("AM_DWH_HOST", "AM_DWH_USER", "AM_DWH_PASSWORD")
    miss = [k for k in need if not os.getenv(k)]
    if miss:
        raise RuntimeError("Не заданы настройки хранилища в .env: " + ", ".join(miss))
    return psycopg.connect(
        host=os.getenv("AM_DWH_HOST"), port=os.getenv("AM_DWH_PORT", "25060"),
        dbname=os.getenv("AM_DWH_DB", "trendsetter_dwh"), user=os.getenv("AM_DWH_USER"),
        password=os.getenv("AM_DWH_PASSWORD"), sslmode=os.getenv("AM_DWH_SSLMODE", "require"),
        connect_timeout=20, application_name="ts_am_sync", autocommit=True)


def _copy(src, dst, query, table: str, cols: str) -> int:
    """COPY из запроса к хранилищу прямо в локальную таблицу, без промежуточных файлов."""
    from psycopg import sql
    q = query if isinstance(query, sql.Composable) else sql.SQL(query)
    with src.cursor() as sc, dst.cursor() as dc:
        with sc.copy(sql.SQL("COPY ({}) TO STDOUT").format(q)) as out:
            with dc.copy(sql.SQL(f"COPY {table} ({cols}) FROM STDIN")) as inp:
                for chunk in out:
                    inp.write(chunk)
        return dc.rowcount


def _watermark(dst, group: str):
    with dst.cursor() as c:
        c.execute(f"SELECT max(updated_at) FROM {SCHEMA}.{group}")
        return c.fetchone()[0]


def _load_full(src, dst, name: str) -> int:
    with dst.cursor() as c:
        c.execute(f"TRUNCATE {SCHEMA}.{name}")
    return _copy(src, dst, T[name][1], f"{SCHEMA}.{name}", cols_of(name))


def _load_group(src, dst, group: str, wm, log) -> dict:
    """Документы, изменённые после wm − OVERLAP: строки этих документов заменяются целиком."""
    from psycopg import sql
    names = [n for n, v in T.items() if v[2] == group]
    rows = {}
    with dst.cursor() as c:
        for n in names:
            c.execute(f"CREATE TEMP TABLE _stg_{n} (LIKE {SCHEMA}.{n}) ON COMMIT DROP")
    for n in names:
        q = sql.SQL("{} WHERE updated_at > {}::timestamptz - interval {}").format(
            sql.SQL(T[n][1]), sql.Literal(wm), sql.Literal(OVERLAP))
        rows[n] = _copy(src, dst, q, f"_stg_{n}", cols_of(n))
    ids = " UNION ".join(f"SELECT {T[n][3]} FROM _stg_{n}" for n in names)
    with dst.cursor() as c:
        c.execute(f"CREATE TEMP TABLE _ids_{group} ON COMMIT DROP AS {ids}")
        for n in names:
            c.execute(f"DELETE FROM {SCHEMA}.{n} WHERE {T[n][3]} IN (SELECT * FROM _ids_{group})")
            c.execute(f"INSERT INTO {SCHEMA}.{n} SELECT * FROM _stg_{n}")
    log(f"  {group}: изменено документов — строк " + ", ".join(f"{n} {r}" for n, r in rows.items()))
    return rows


def run(full: bool = False, log=print) -> dict:
    from conns import connect_db
    t0 = time.time()
    mode = "full" if full else "incremental"
    rows: dict = {}
    dst = connect_db()
    try:
        with dst.cursor() as c:
            for q in ddl():
                c.execute(q)
            c.execute("INSERT INTO am_dwh.sync_log (started_at, mode) VALUES (now(), %s) RETURNING id", (mode,))
            log_id = c.fetchone()[0]
        dst.commit()
        try:
            src = _src_connect()
            with src:
                with src.cursor() as c:
                    c.execute("SELECT updated_at FROM bi.data_freshness WHERE entity = 'last_package'")
                    r = c.fetchone()
                    last_package = r[0] if r else None
                for name, (_cols, _q, group, _key) in T.items():
                    if group is None and not full:
                        continue
                    if group is not None and not full and name != group:
                        continue                      # строки группы грузятся вместе с шапкой
                    if group is None or full:
                        rows[name] = _load_full(src, dst, name)
                        log(f"  {name}: {rows[name]} строк")
                        continue
                    wm = _watermark(dst, group)
                    if wm is None:                    # пустая таблица — первая загрузка группы целиком
                        for n in (k for k, v in T.items() if v[2] == group):
                            rows[n] = _load_full(src, dst, n)
                            log(f"  {n}: {rows[n]} строк (первая загрузка)")
                    else:
                        rows.update(_load_group(src, dst, group, wm, log))
            with dst.cursor() as c:
                for q in mart_sql():
                    c.execute(q)
                if full:
                    for q in SNAPSHOT:
                        c.execute(q)
                    rows["stock_daily"] = c.rowcount
                c.execute("SELECT max(issued_at_local) FROM am_dwh.receipt WHERE is_active")
                data_to = c.fetchone()[0]
                for m in MARTS:
                    c.execute(f"SELECT count(*) FROM am_dwh.{m}")
                    rows[m] = c.fetchone()[0]
                c.execute("UPDATE am_dwh.sync_log SET finished_at = now(), ok = true, rows = %s, "
                          "last_package = %s, data_to = %s, message = %s WHERE id = %s",
                          (json.dumps(rows), last_package, data_to, f"{time.time() - t0:.0f} с", log_id))
            dst.commit()
            log(f"Готово за {time.time() - t0:.0f} с: продажи по {data_to}, последний пакет из 1С {last_package}; "
                f"витрины: " + ", ".join(f"{m} {rows[m]}" for m in MARTS))
            return rows
        except Exception as e:
            dst.rollback()
            with dst.cursor() as c:
                c.execute("UPDATE am_dwh.sync_log SET finished_at = now(), ok = false, message = %s WHERE id = %s",
                          (str(e)[:2000], log_id))
            dst.commit()
            raise
    finally:
        dst.close()
