from django.db import migrations


def seed(apps, schema_editor):
    """Должности из загруженных ведомостей → справочник; трудовым договорам — последняя должность из ведомости."""
    Position = apps.get_model("payroll", "Position")
    Line = apps.get_model("payroll", "PayrollLine")
    Contract = apps.get_model("contracts", "Contracts")
    names, last = {}, {}
    for ct, pos_ru, pos in Line.objects.order_by("period").values_list("contract_id", "position_ru", "position"):
        name = " ".join(str(pos_ru or pos or "").split())
        if not name:
            continue
        names.setdefault(name.lower(), name)
        if ct:
            last[ct] = names[name.lower()]
    objs = {n: Position.objects.get_or_create(name=n)[0] for n in names.values()}
    for ct, name in last.items():
        Contract.objects.filter(pk=ct, position__isnull=True).update(position=objs[name])


class Migration(migrations.Migration):
    dependencies = [
        ("payroll", "0007_position"),
        ("contracts", "0023_contracts_position"),
    ]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
