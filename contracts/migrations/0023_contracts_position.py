import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("contracts", "0022_conditions_vat_mode_by_payment"),
        ("payroll", "0007_position"),
    ]

    operations = [
        migrations.AddField(
            model_name="contracts",
            name="position",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name="contracts", to="payroll.position", verbose_name="Должность",
                                    help_text="Для трудового договора: должность сотрудника из справочника"),
        ),
    ]
