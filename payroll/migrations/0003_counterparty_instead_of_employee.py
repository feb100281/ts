"""Сотрудник ведомости — контрагент с трудовым договором (без отдельного справочника)."""
import django.db.models.deletion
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
           pl.income_tax, pl.pension, pl.stamp, pl.insurance, pl.employer
    FROM payroll_payrollline pl
    JOIN corporate_owners o ON o.id = pl.owner_id
    LEFT JOIN counterparties_counterparty cp ON cp.id = pl.counterparty_id
    LEFT JOIN contracts_contracts c ON c.id = pl.contract_id
    LEFT JOIN contracts_contractstitle ct ON ct.id = c.title_id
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
        WHERE c.currency = x.cur AND c.base_currency = 'RUB' AND c.date <= x.period
        ORDER BY c.date DESC LIMIT 1) END AS k
) r;
"""


class Migration(migrations.Migration):

    dependencies = [
        ("payroll", "0002_payroll_pl_view"),
        ("contracts", "0022_conditions_vat_mode_by_payment"),
        ("counterparties", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL("DROP VIEW IF EXISTS public.payroll_pl_all;", migrations.RunSQL.noop),
        migrations.RemoveField(model_name="payrollline", name="employee"),
        migrations.DeleteModel(name="Employee"),
        migrations.AddField(
            model_name="payrollline", name="counterparty",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name="payroll_lines", to="counterparties.counterparty",
                                    verbose_name="Сотрудник (контрагент)"),
        ),
        migrations.AddField(
            model_name="payrollline", name="contract",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name="payroll_lines", to="contracts.contracts",
                                    verbose_name="Трудовой договор"),
        ),
        migrations.AlterField(
            model_name="payrollline", name="person_key",
            field=models.CharField(blank=True, db_index=True, default="", max_length=64,
                                   help_text="Отпечаток номера соцкарты / СНИЛС; сам номер не хранится",
                                   verbose_name="Ключ сотрудника"),
        ),
        migrations.RunSQL(VIEW, "DROP VIEW IF EXISTS public.payroll_pl_all;"),
    ]
