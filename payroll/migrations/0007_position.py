from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("payroll", "0006_employer_ns_ru_labels"),
    ]

    operations = [
        migrations.CreateModel(
            name="Position",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=255, unique=True, verbose_name="Должность")),
            ],
            options={"verbose_name": "Должность", "verbose_name_plural": "Должности", "ordering": ["name"]},
        ),
    ]
