from django.db import migrations, models


def _f(*fields):
    return [("id", models.BigIntegerField(primary_key=True, serialize=False))] + list(fields)


class Migration(migrations.Migration):
    """Витрины am_dwh создаёт и заполняет команда am_dwh_sync; здесь только описание моделей."""

    dependencies = [
        ("sales", "0015_retailsalename"),
    ]

    operations = [
        migrations.CreateModel(name="AmDwhSale", fields=_f(), options={
            "managed": False, "db_table": 'am_dwh"."mart_sales',
            "verbose_name": "Армения: строка продаж (оперативно)"}),
        migrations.CreateModel(name="AmDwhStock", fields=_f(), options={
            "managed": False, "db_table": 'am_dwh"."mart_stock',
            "verbose_name": "Армения: остаток (оперативно)"}),
        migrations.CreateModel(name="AmDwhPayment", fields=_f(), options={
            "managed": False, "db_table": 'am_dwh"."mart_payments',
            "verbose_name": "Армения: оплаты (оперативно)"}),
        migrations.CreateModel(name="AmDwhSync", fields=_f(), options={
            "managed": False, "db_table": 'am_dwh"."sync_log',
            "verbose_name": "Армения: загрузка из хранилища"}),
    ]
