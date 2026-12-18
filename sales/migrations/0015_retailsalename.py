from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sales", "0014_retailsale_source_sha1"),
    ]

    operations = [
        migrations.CreateModel(
            name="RetailSaleName",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=500, unique=True, verbose_name="Наименование")),
                ("name_ru", models.CharField(blank=True, default="", max_length=500, verbose_name="По-русски")),
                ("manual", models.BooleanField(default=False, help_text="Автоперевод такую строку больше не трогает",
                                               verbose_name="Исправлено вручную")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Изменено")),
            ],
            options={"verbose_name": "Перевод наименования", "verbose_name_plural": "Переводы наименований",
                     "ordering": ["name"]},
        ),
    ]
