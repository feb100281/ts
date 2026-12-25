from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("gear", "0011_retailsales"),
    ]

    operations = [
        migrations.CreateModel(
            name="AmOps",
            fields=[("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID"))],
            options={"verbose_name": "Армения · оперативные продажи",
                     "verbose_name_plural": "Армения · оперативные продажи", "managed": False},
        ),
    ]
