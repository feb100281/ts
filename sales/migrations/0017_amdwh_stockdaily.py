from django.db import migrations, models


class Migration(migrations.Migration):
    """Таблицу am_dwh.stock_daily создаёт и пополняет команда am_dwh_sync; здесь только описание модели."""

    dependencies = [
        ("sales", "0016_amdwh"),
    ]

    operations = [
        migrations.CreateModel(name="AmDwhStockDaily",
                               fields=[("id", models.BigIntegerField(primary_key=True, serialize=False))],
                               options={"managed": False, "db_table": 'am_dwh"."stock_daily',
                                        "verbose_name": "Армения: остаток на конец дня"}),
    ]
