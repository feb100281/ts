from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payroll", "0008_seed_positions")]

    operations = [
        migrations.AddField(
            model_name="position",
            name="aliases",
            field=models.TextField(blank=True, default="", verbose_name="Как написано в ведомостях",
                                   help_text="По строке на вариант. Прежнее название при переименовании "
                                             "добавляется сюда само — такие должности в ведомостях показываются "
                                             "под этим названием"),
        ),
    ]
