"""Представление payroll_pl_all: начисление зарплаты по ведомостям в формате pl_for_csv (в рублях)."""
from django.db import migrations

SQL = r"""
CREATE OR REPLACE VIEW public.payroll_pl_all AS
WITH acc AS (
    SELECT id, concat_ws(' ', code, name) AS account_name FROM corporate_coa WHERE code = '610000' LIMIT 1
),
it AS (
    SELECT s.id, concat_ws(' ', p.code, p.name) AS grp
    FROM corporate_cfitems s LEFT JOIN corporate_cfitems p ON p.id = s.parent_id
    WHERE s.code = '550100' LIMIT 1
),
l AS (
    SELECT pl.owner_id, pl.period, o.name AS company, upper(COALESCE(o.currency, 'RUB')) AS cur,
           COALESCE(e.name, NULLIF(pl.name_ru, ''), pl.name_orig) AS cp_name, e.counterparty_id AS cp_id,
           pl.accrued - pl.income_tax - pl.pension - pl.stamp - pl.insurance AS net,
           pl.income_tax, pl.pension, pl.stamp, pl.insurance, pl.employer
    FROM payroll_payrollline pl
    JOIN corporate_owners o ON o.id = pl.owner_id
    LEFT JOIN payroll_employee e ON e.id = pl.employee_id
),
x AS (
    SELECT l.*, k.item, k.val
    FROM l, LATERAL (VALUES
        ('Заработная плата по ведомости (без налогов и взносов)', l.net),
        ('Подоходный налог по ведомости', l.income_tax),
        ('Пенсионный взнос по ведомости', l.pension),
        ('Гербовый взнос по ведомости', l.stamp),
        ('Страховой взнос по ведомости', l.insurance),
        ('Взносы работодателя по ведомости', l.employer)
    ) AS k(item, val)
    WHERE k.val <> 0
)
SELECT x.period AS date_from,
       acc.id AS acc_id,
       it.id AS subconto_id,
       NULL::bigint AS contract_id,
       x.cp_id,
       acc.account_name,
       it.grp AS cost_item_group,
       '550100 ' || x.item AS cost_item,
       'Начисление по ведомости' AS contract_name,
       x.cp_name,
       round(x.val * r.k, 2) AS dt,
       0::numeric AS cr,
       -round(x.val * r.k, 2) AS amount,
       'Расчётная ведомость' AS description,
       x.owner_id AS company_id,
       x.company
FROM x CROSS JOIN acc CROSS JOIN it
CROSS JOIN LATERAL (
    SELECT CASE WHEN x.cur = 'RUB' THEN 1::numeric ELSE (
        SELECT c.rate FROM macro_currencyrate c
        WHERE c.currency = x.cur AND c.base_currency = 'RUB' AND c.date <= x.period
        ORDER BY c.date DESC LIMIT 1) END AS k
) r;
"""


class Migration(migrations.Migration):

    dependencies = [
        ("payroll", "0001_initial"),
        ("macro", "0006_taxrates_income_limit"),
    ]

    operations = [migrations.RunSQL(SQL, "DROP VIEW IF EXISTS public.payroll_pl_all;")]
