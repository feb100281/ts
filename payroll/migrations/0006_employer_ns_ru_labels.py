"""Взносы от несчастных случаев отдельно; подписи статей для РФ — как у ЗУП."""
from django.db import migrations, models

VIEW = r"""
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
           COALESCE(cp.name, NULLIF(pl.name_ru, ''), pl.name_orig) AS cp_name, pl.counterparty_id AS cp_id,
           pl.contract_id,
           CASE WHEN c.id IS NULL THEN 'Начисление по ведомости'
                ELSE concat_ws(' ', ct.title, '№', COALESCE(c.number, 'б/н'), 'от',
                               COALESCE(to_char(c.date, 'DD.MM.YYYY'), 'б/д')) END AS contract_name,
           pl.accrued - pl.income_tax - pl.pension - pl.stamp - pl.insurance AS net,
           pl.income_tax, pl.pension, pl.stamp, pl.insurance,
           pl.employer - pl.employer_ns AS employer_main, pl.employer_ns, (o.country = 'RU') AS ru
    FROM payroll_payrollline pl
    JOIN corporate_owners o ON o.id = pl.owner_id
    LEFT JOIN counterparties_counterparty cp ON cp.id = pl.counterparty_id
    LEFT JOIN contracts_contracts c ON c.id = pl.contract_id
    LEFT JOIN contracts_contractstitle ct ON ct.id = c.title_id
),
x AS (
    SELECT l.*, k.item, k.val
    FROM l, LATERAL (VALUES
        (CASE WHEN l.ru THEN 'Заработная плата по ведомости ЗУП (без НДФЛ)'
              ELSE 'Заработная плата по ведомости (без налогов и взносов)' END, l.net),
        (CASE WHEN l.ru THEN 'НДФЛ по ведомости ЗУП' ELSE 'Подоходный налог по ведомости' END, l.income_tax),
        ('Пенсионный взнос по ведомости', l.pension),
        ('Гербовый взнос по ведомости', l.stamp),
        ('Страховой взнос по ведомости', l.insurance),
        (CASE WHEN l.ru THEN 'Страховые взносы: единый тариф' ELSE 'Взносы работодателя по ведомости' END,
         l.employer_main),
        ('Страховые взносы: несчастные случаи и профзаболевания', l.employer_ns)
    ) AS k(item, val)
    WHERE k.val <> 0
)
SELECT (x.period + interval '1 month' - interval '1 day')::date AS date_from,
       acc.id AS acc_id,
       it.id AS subconto_id,
       x.contract_id,
       x.cp_id,
       acc.account_name,
       it.grp AS cost_item_group,
       '550100 ' || x.item AS cost_item,
       x.contract_name,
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
        WHERE c.currency = x.cur AND c.base_currency = 'RUB'
          AND c.date <= (x.period + interval '1 month' - interval '1 day')::date
        ORDER BY c.date DESC LIMIT 1) END AS k
) r;
"""


class Migration(migrations.Migration):

    dependencies = [("payroll", "0005_view_month_end_rate")]

    operations = [
        migrations.RunSQL("DROP VIEW IF EXISTS public.payroll_pl_all;", migrations.RunSQL.noop),
        migrations.AddField(
            model_name="payrollline", name="employer_ns",
            field=models.DecimalField(decimal_places=2, default=0, max_digits=16,
                                      verbose_name="в т.ч. взносы от несчастных случаев"),
        ),
        migrations.RunSQL(VIEW, "DROP VIEW IF EXISTS public.payroll_pl_all;"),
    ]
