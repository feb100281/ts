from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("cards", "0009_upd_channel")]

    operations = [
        migrations.AddField(
            model_name="upddata",
            name="pack_qty",
            field=models.PositiveIntegerField(
                default=1, db_default=1, verbose_name="Штук в упаковке",
                help_text="1 единица УПД (коробка) = N штук на WB; количество × N, цена ÷ N"),
        ),
    ]
