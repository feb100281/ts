import django.db.models.deletion
from django.db import migrations, models


def money(label):
    return models.DecimalField(decimal_places=2, default=0, max_digits=16, verbose_name=label)


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("corporate", "0018_owners_activity_start"),
        ("counterparties", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Employee",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=255, verbose_name="ФИО")),
                ("name_orig", models.CharField(blank=True, default="", max_length=255, verbose_name="ФИО в ведомости")),
                ("tab_no", models.CharField(blank=True, default="", max_length=50, verbose_name="Табельный номер")),
                ("person_key", models.CharField(blank=True, db_index=True, default="", max_length=64,
                                                help_text="Отпечаток номера соцкарты / СНИЛС; сам номер не хранится",
                                                verbose_name="Ключ сотрудника")),
                ("is_active", models.BooleanField(default=True, verbose_name="Работает")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Создан")),
                ("counterparty", models.ForeignKey(blank=True, help_text="Для сверки с выплатами по банку", null=True,
                                                   on_delete=django.db.models.deletion.SET_NULL,
                                                   to="counterparties.counterparty", verbose_name="Контрагент")),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="corporate.owners",
                                            verbose_name="Компания")),
            ],
            options={"verbose_name": "Сотрудник", "verbose_name_plural": "Сотрудники", "ordering": ["owner", "name"]},
        ),
        migrations.AddConstraint(
            model_name="employee",
            constraint=models.UniqueConstraint(condition=models.Q(("person_key", ""), _negated=True),
                                               fields=("owner", "person_key"), name="uniq_employee_owner_key"),
        ),
        migrations.CreateModel(
            name="PayrollLine",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("period", models.DateField(db_index=True, verbose_name="Месяц")),
                ("person_key", models.CharField(blank=True, db_index=True, default="", max_length=64,
                                                verbose_name="Ключ сотрудника")),
                ("tab_no", models.CharField(blank=True, default="", max_length=50, verbose_name="Табельный номер")),
                ("name_orig", models.CharField(max_length=255, verbose_name="ФИО в ведомости")),
                ("name_ru", models.CharField(blank=True, default="", max_length=255, verbose_name="ФИО")),
                ("department", models.CharField(blank=True, default="", max_length=100, verbose_name="Подразделение")),
                ("position", models.CharField(blank=True, default="", max_length=255, verbose_name="Должность")),
                ("position_ru", models.CharField(blank=True, default="", max_length=255,
                                                 verbose_name="Должность по-русски")),
                ("contract_type", models.CharField(blank=True, default="", max_length=50, verbose_name="Тип договора")),
                ("accrued", money("Начислено всего")),
                ("base", money("Оклад (штат)")),
                ("hourly", money("Почасовая оплата и надбавки")),
                ("other", money("Прочие доплаты")),
                ("vacation", money("Отпускные")),
                ("sick", money("Больничные")),
                ("final", money("Окончательный расчёт")),
                ("income_tax", money("Подоходный налог / НДФЛ")),
                ("pension", money("Пенсионный взнос")),
                ("stamp", money("Гербовый взнос")),
                ("insurance", money("Страховой взнос (удержан)")),
                ("withheld_other", money("Прочие удержания")),
                ("paid", money("Выплачено в месяце")),
                ("to_pay", money("К выплате")),
                ("employer", money("Взносы работодателя")),
                ("items", models.JSONField(blank=True, default=dict, verbose_name="Все графы ведомости")),
                ("source_file", models.CharField(blank=True, default="", max_length=255, verbose_name="Файл")),
                ("source_sha1", models.CharField(blank=True, db_index=True, default="", max_length=40,
                                                 verbose_name="Отпечаток файла")),
                ("loaded_at", models.DateTimeField(auto_now_add=True, verbose_name="Загружено")),
                ("employee", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                               related_name="lines", to="payroll.employee", verbose_name="Сотрудник")),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="corporate.owners",
                                            verbose_name="Компания")),
            ],
            options={"verbose_name": "Строка ведомости", "verbose_name_plural": "Расчётные ведомости",
                     "ordering": ["-period", "owner", "department", "name_ru"]},
        ),
        migrations.AddIndex(
            model_name="payrollline",
            index=models.Index(fields=["owner", "period"], name="payroll_owner_period"),
        ),
    ]
