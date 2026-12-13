# payroll/management/commands/payroll_import_zup.py
"""Перенос истории ЗУП (data/zup/*.parquet от команды zup_payroll) в расчётные ведомости базы.

    python manage.py payroll_import_zup                 # все месяцы, которых ещё нет в базе
    python manage.py payroll_import_zup --month 2026-11 --force
    python manage.py payroll_import_zup --dry-run
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Перенести начисления ЗУП из data/zup/*.parquet в payroll (расчётные ведомости)"

    def add_arguments(self, parser):
        parser.add_argument("--owner", help="Компания РФ: id или часть названия (по умолчанию — единственная "
                                            "компания группы «Трендсеттер РФ» с ЗУП)")
        parser.add_argument("--dir", default=str(Path(settings.BASE_DIR) / "data" / "zup"))
        parser.add_argument("--month", help="Только этот месяц YYYY-MM")
        parser.add_argument("--force", action="store_true", help="Заменить месяцы, которые уже есть в базе")
        parser.add_argument("--dry-run", action="store_true", help="Только показать, что будет загружено")

    def handle(self, *args, **o):
        import pandas as pd
        from corporate.models import Owners
        from payroll.loader import _write, person_key
        from payroll.models import PayrollLine
        from payroll.parsers.ru_zup import assemble

        owner = self._owner(o.get("owner"))
        src = Path(o["dir"])
        pf, cf = sorted(src.glob("payroll*.parquet")), sorted(src.glob("contributions*.parquet"))
        if not pf:
            raise CommandError(f"В {src} нет payroll*.parquet")
        pay = pd.concat([pd.read_parquet(f) for f in pf], ignore_index=True)
        con = pd.concat([pd.read_parquet(f) for f in cf], ignore_index=True) if cf else pd.DataFrame()
        for df in (pay, con):
            if not df.empty:
                df["period"] = pd.to_datetime(df["period"]).dt.date
                num = df.select_dtypes("number").columns
                df[num] = df[num].fillna(0)
        have = set(PayrollLine.objects.filter(owner=owner).values_list("period", flat=True).distinct())
        months = sorted(set(pay["period"]))
        if o.get("month"):
            months = [m for m in months if f"{m:%Y-%m}" == o["month"]]
        done = 0
        for m in months:
            if m in have and not o.get("force"):
                self.stdout.write(f"{m:%m.%Y}: уже в базе — пропуск (--force, чтобы заменить)")
                continue
            rows = [{k: (None if (isinstance(v, float) and v != v) else v) for k, v in r.items()}
                    for r in pay[pay["period"] == m].to_dict("records")]
            for r in rows:
                r["tab_no"] = str(r.get("tab_no") or "")
                r["position"] = str(r.get("position") or "")
            contrib = con[con["period"] == m].to_dict("records") if not con.empty else []
            for x in contrib:
                if not isinstance(x.get("full_name"), str) or not x["full_name"]:
                    x["full_name"] = None
            out, warn = assemble(rows, contrib)
            acc = sum(float(r.money.get("accrued", 0)) for r in out)
            if o.get("dry_run"):
                self.stdout.write(f"{m:%m.%Y}: строк {len(out)}, начислено {acc:,.2f}".replace(",", " "))
                continue
            specs = [dict(name=r.name, name_ru=r.name, position=r.position, position_ru=r.position, tab_no=r.tab_no,
                          key=person_key(owner, "", r.name), department="", contract_type="", money=r.money,
                          items=r.items) for r in out]
            _write(owner, m, specs, pf + cf, warn, self.stdout.write)
            done += 1
        self.stdout.write(self.style.SUCCESS(f"Готово: перенесено месяцев {done} → {owner.name}"))

    @staticmethod
    def _owner(arg):
        from corporate.models import Owners
        if arg:
            qs = Owners.objects.filter(pk=int(arg)) if str(arg).isdigit() else Owners.objects.filter(name__icontains=arg)
        else:
            qs = Owners.objects.filter(report_group="Трендсеттер РФ", country="RU")
        qs = list(qs)
        if len(qs) != 1:
            names = ", ".join(f"{o.pk}: {o.name}" for o in qs) or "нет"
            raise CommandError(f"Укажите --owner (id или часть названия). Найдено: {names}")
        return qs[0]
