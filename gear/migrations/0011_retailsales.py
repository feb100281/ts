from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("gear", "0010_exports_checks"),
    ]

    operations = [
        migrations.CreateModel(
            name="RetailSales",
            fields=[("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID"))],
            options={"verbose_name": "Розничные продажи", "verbose_name_plural": "Розничные продажи", "managed": False},
        ),
    ]
