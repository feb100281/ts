"""Внутригрупповые операции компании: откуда расхождение по валютам.

    python manage.py ic_check --owner "АРМЕНИЯ"

Строки с галочкой «внутригрупповая» группируются по валюте счёта, направлению, счёту на другой стороне
(чей это счёт, есть ли ответная строка) и статье CF.
"""
from collections import defaultdict
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db.models import Q

from corporate.models import BankAccount, Owners
from treasury.models import CfData


class Command(BaseCommand):
    help = "Разбор внутригрупповых операций компании"

    def add_arguments(self, p):
        p.add_argument("--owner", required=True, help="часть названия компании")
        p.add_argument("--top", type=int, default=15)

    def handle(self, *a, **o):
        owner = Owners.objects.filter(name__icontains=o["owner"]).first()
        if not owner:
            self.stdout.write("компания не найдена")
            return
        ours = {b.account: b for b in BankAccount.objects.select_related("corporate")}
        rows = (CfData.objects.filter(owner=owner, intercompany=True)
                .select_related("ba", "cfitem", "contract", "cp_final")
                .values_list("id", "ba__account", "ba__currency", "date", "dt", "cr", "payer_account",
                             "reciver_account", "cfitem__code", "cfitem__name", "cp_final__name", "temp"))
        self.stdout.write(f"{owner.name}: внутригрупповых строк {len(rows)}")
        g = defaultdict(lambda: [0, Decimal(0), None])
        mirror_miss = defaultdict(lambda: [0, Decimal(0)])
        for _id, acc, cur, d, dt, cr, pa, ra, code, cname, cp, temp in rows:
            incoming = (dt or 0) > 0
            other = pa if incoming else ra
            amt = (dt or 0) if incoming else (cr or 0)
            ob = ours.get(other)
            who = f"{ob.corporate.name} {ob.currency} …{other[-4:]}" if ob else f"не наш счёт {other or '—'}"
            key = (cur, "приход" if incoming else "расход", who, f"{code or '—'} {cname or ''}".strip())
            g[key][0] += 1
            g[key][1] += amt
            g[key][2] = (temp or "")[:70]
            if ob:                                        # есть ли ответная строка на счёте другой стороны
                back = CfData.objects.filter(ba__account=other, date__range=(d, d)).filter(
                    Q(cr=amt) if incoming else Q(dt=amt)).exists()
                if not back:
                    k = (cur, who)
                    mirror_miss[k][0] += 1
                    mirror_miss[k][1] += amt
        self.stdout.write("\nвалюта | направление | счёт другой стороны | статья CF | строк | сумма | пример назначения")
        for k, (n, s, ex) in sorted(g.items(), key=lambda x: -x[1][1])[:o["top"] * 3]:
            self.stdout.write(f"{k[0]} | {k[1]} | {k[2]} | {k[3]} | {n} | {s:,.2f} | {ex}")
        if mirror_miss:
            self.stdout.write("\nнет ответной строки на счёте другой стороны (та же дата и сумма):")
            for (cur, who), (n, s) in sorted(mirror_miss.items(), key=lambda x: -x[1][1]):
                self.stdout.write(f"  {cur} → {who}: {n} строк, {s:,.2f}")
