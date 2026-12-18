from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("payroll", "0003_counterparty_instead_of_employee")]

    operations = [
        migrations.CreateModel(
            name="PayrollDashboard",
            fields=[("id", models.BigAutoField(
                auto_created=True, primary_key=True, serialize=False, verbose_name="ID"))],
            options={"verbose_name": "Дашборд и загрузка", "verbose_name_plural": "Дашборд и загрузка",
                     "managed": False},
        ),
        migrations.AlterModelOptions(
            name="payrollline",
            options={"ordering": ["-period", "owner", "department", "name_ru"],
                     "verbose_name": "Строка ведомости", "verbose_name_plural": "Строки ведомостей"},
        ),
    ]
