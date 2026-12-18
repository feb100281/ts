# payroll/loader.py
"""Загрузка расчётных ведомостей в payroll.PayrollLine: месяц компании заменяется целиком.

Сотрудник — контрагент с трудовым договором с этой компанией. Новых контрагентов и договоров
загрузка не создаёт: только предупреждает.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from pathlib import Path

from django.conf import settings
from django.db import transaction

from .models import PayrollLine
from .parsers import am_wchess

CYR = re.compile(r"[А-Яа-яЁё]")
ARM = re.compile(r"[Ա-֏]")

PROMPT = (
    "Переведи на русский строки из армянской расчётной ведомости. ФИО — русской транслитерацией "
    "в порядке «Фамилия Имя Отчество» (отчество — по армянскому образцу, например «Арсени» → «Арсенович»), "
    "должности — переводом, коротко. Ответ — только JSON-массив строк той же длины и в том же порядке."
)


def person_key(owner, card: str, name: str) -> str:
    """Отпечаток номера соцкарты (номер не хранится); без номера — по ФИО."""
    card = re.sub(r"\D", "", card or "")
    src = f"card:{owner.country}:{card}" if card else "name:" + re.sub(r"\s+", " ", name.upper()).strip()
    return hmac.new(settings.SECRET_KEY.encode(), src.encode(), hashlib.sha256).hexdigest()[:40]


def _ru_part(s: str) -> str | None:
    """«Արմ…/Рус…» → русская часть, если есть."""
    parts = [p.strip(" ./") for p in re.split(r"/", s) if p.strip(" ./")]
    ru = [p for p in parts if CYR.search(p) and not ARM.search(p)]
    return ru[0] if ru else (s if not ARM.search(s) else None)


def _translate(texts: list[str], log) -> dict:
    texts = sorted({t for t in texts if t})
    if not texts:
        return {}
    known = dict(PayrollLine.objects.filter(name_orig__in=texts).exclude(name_ru="")
                 .values_list("name_orig", "name_ru"))
    known.update(PayrollLine.objects.filter(position__in=texts).exclude(position_ru="")
                 .values_list("position", "position_ru"))
    todo = [t for t in texts if t not in known]
    if todo:
        try:
            from gear.app.daily_sales.assistant import llm
            from sales.name_translate import _parse
            resp = llm._post({"model": llm._model(), "max_tokens": 6000, "system": PROMPT,
                              "messages": [{"role": "user", "content": json.dumps(todo, ensure_ascii=False)}]})
            text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
            out = _parse(text)
            if len(out) == len(todo):
                known.update({a: str(b).strip()[:255] for a, b in zip(todo, out)})
            else:
                log(f"  перевод: вернулось {len(out)} строк вместо {len(todo)} — оставлены оригиналы")
        except Exception as e:
            log(f"  перевод не выполнен ({type(e).__name__}: {e}) — оставлены оригиналы")
    return known


def _words(s: str) -> list[str]:
    return re.sub(r"[^\wЁё ]", " ", (s or "").upper().replace("Ё", "Е")).split()


def _close(a: str, b: str) -> bool:
    """Одно слово с точностью до окончания: «Лаврикова» ≈ «Лавриков», «Воробьёва» ≈ «Воробьев»;
    инициал совпадает с полным словом: «В» ≈ «ВАЛЕРИЙ»."""
    if a == b:
        return True
    if (len(a) == 1 or len(b) == 1) and a[:1] == b[:1]:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 4 and long_.startswith(short) and len(long_) - len(short) <= 2


def _same_person(a: str, b: str) -> bool:
    """Совпадают фамилия и имя (в любом порядке, фамилия — с точностью до окончания);
    отчество — если указано у обоих."""
    x, y = _words(a), _words(b)
    if len(x) < 2 or len(y) < 2:
        return False
    direct = _close(x[0], y[0]) and _close(x[1], y[1]) and min(len(x[0]), len(y[0])) > 1
    swapped = _close(x[0], y[1]) and x[1] == y[0] or _close(x[1], y[0]) and x[0] == y[1]
    if not (direct or swapped):
        return False
    return not (len(x) > 2 and len(y) > 2 and not _close(x[2], y[2]))


class Matcher:
    """Подбор контрагента для строки ведомости.

    1) та же соцкарта уже привязана в прошлых месяцах — тот же контрагент (переживает смену фамилии);
    2) ФИО совпадает с контрагентом, у которого трудовой договор с этой компанией.
    """

    def __init__(self, owner):
        from contracts.models import Contracts
        self.owner = owner
        self.known = {k: (cp, ct) for k, cp, ct in PayrollLine.objects.filter(owner=owner, counterparty__isnull=False)
                      .order_by("period").values_list("person_key", "counterparty_id", "contract_id")}
        self.labor = list(Contracts.objects.filter(owner=owner, title__title__icontains="трудов")
                          .select_related("cp").order_by("-date"))

    def match(self, key: str, name: str, card: str = ""):
        """(counterparty_id, contract_id, причина, если не найден)."""
        if key in self.known:
            return (*self.known[key], None)
        card = re.sub(r"\D", "", card or "")
        if card:                                       # в карточке контрагента ИНН = номер соцкарты
            by_tax = [ct for ct in self.labor if re.sub(r"\D", "", ct.cp.tax_id or "") == card]
            if by_tax:
                return by_tax[0].cp_id, by_tax[0].id, None
        hits = {}
        for ct in self.labor:
            if _same_person(name, ct.cp.name):
                hits.setdefault(ct.cp_id, ct.id)
        if len(hits) == 1:
            cp, ct = next(iter(hits.items()))
            return cp, ct, None
        if len(hits) > 1:
            return None, None, "несколько контрагентов с таким ФИО"
        from counterparties.models import Counterparty
        w = _words(name)
        if w and any(_same_person(name, n) for n in
                     Counterparty.objects.filter(name__icontains=w[0]).values_list("name", flat=True)[:50]):
            return None, None, "контрагент есть, но нет трудового договора с компанией"
        return None, None, "нет контрагента"


def rematch(owner=None) -> int:
    """Повторно сопоставить непривязанные строки (после того, как завели контрагента / договор)."""
    from corporate.models import Owners
    n = 0
    for o in Owners.objects.filter(pk__in=PayrollLine.objects.filter(counterparty__isnull=True)
                                   .filter(**({"owner": owner} if owner else {})).values("owner")):
        m = Matcher(o)
        for ln in PayrollLine.objects.filter(owner=o, counterparty__isnull=True):
            cp, ct, _ = m.match(ln.person_key, ln.name_ru or ln.name_orig)
            if cp:
                PayrollLine.objects.filter(pk=ln.pk).update(counterparty_id=cp, contract_id=ct)
                m.known[ln.person_key] = (cp, ct)
                n += 1
    return n


def spread(line: PayrollLine) -> int:
    """Ручная привязка строки — на все месяцы этого сотрудника (по соцкарте)."""
    if not line.counterparty_id or not line.person_key:
        return 0
    return PayrollLine.objects.filter(owner=line.owner, person_key=line.person_key).update(
        counterparty=line.counterparty, contract=line.contract)


def load_files(paths, owner, log=print) -> list[dict]:
    """Армения: шахматка (по файлу на месяц). РФ: «Ведомость» + «Взносы» ЗУП — по месяцу или сразу за период
    (ведомость — блоки по месяцам, взносы — по «Месяцу получения дохода»)."""
    from .parsers import ru_zup
    z = ru_zup._zup()
    out, ved, contrib, vzn_files = [], {}, [], []
    for path in map(Path, paths):
        if am_wchess.is_wchess(path):
            out.append(_load_am(path, owner, log))
            continue
        k = ru_zup.kind(path)
        if k is None:
            raise am_wchess.PayrollFileError(f"{path.name}: формат не распознан (ожидается шахматка 1С Армения "
                                             "или «Расчётная ведомость» / «Проверка расчёта взносов» ЗУП)")
        if k == "ved":
            blocks = ru_zup.ved_blocks(path)
            if not blocks:
                raise am_wchess.PayrollFileError(f"{path.name}: не найден отчётный период")
            for per, rows in blocks:
                ved[per] = (path, rows)
        else:
            c, w = z.parse_vznosy(path)
            single = ru_zup.vzn_single_month(path)          # отчёт за месяц — все строки к нему, как раньше
            for x in c:
                x["income_month"] = single or x["income_month"]
            contrib += c
            vzn_files.append(path)
            for line in w:
                log(f"  ⚠ {line}")
    by_month: dict = {}
    for x in contrib:
        if x["amount"] and x["income_month"]:
            by_month.setdefault(x["income_month"], []).append(x)
    for per in sorted(set(by_month) - set(ved)):
        log(f"{per:%m.%Y}: есть взносы, но нет расчётной ведомости — месяц не загружен")
    if not ved and by_month:
        raise am_wchess.PayrollFileError("есть «Взносы», но нет «Расчётной ведомости» — загрузите оба файла вместе")
    for per in sorted(ved):
        path, block = ved[per]
        rows, _total, warn = z.parse_vedomost(path, rows=block)
        c = by_month.get(per, [])
        if not rows and not c:                         # месяц есть в ведомости, но пустой — очищается
            log(f"{per:%m.%Y}: в ведомости нет сотрудников")
        if not vzn_files:
            warn.append("нет отчёта «Взносы» — взносы работодателя = 0")
        lines, warn = ru_zup.assemble(rows, c, warn)
        specs = [dict(name=r.name, name_ru=r.name, position=r.position, position_ru=r.position, tab_no=r.tab_no,
                      key=person_key(owner, "", r.name), department="", contract_type="", money=r.money,
                      items=r.items) for r in lines]
        out.append(_write(owner, per, specs, [path] + vzn_files, warn, log))
    return out


def load_file(path, owner, log=print) -> dict:
    return load_files([path], owner, log)[0]


def _load_am(path: Path, owner, log) -> dict:
    sheet = am_wchess.parse(path)
    names = {r.name: _ru_part(r.name) for r in sheet.rows}
    poss = {r.position: _ru_part(r.position) for r in sheet.rows}
    tr = _translate([k for k, v in names.items() if not v] + [k for k, v in poss.items() if not v], log)
    specs = [dict(name=r.name, name_ru=names[r.name] or tr.get(r.name, r.name), position=r.position,
                  position_ru=poss[r.position] or tr.get(r.position, r.position), tab_no=r.tab_no,
                  key=person_key(owner, r.social_card, r.name), card=r.social_card, department=r.department,
                  contract_type=r.contract_type, money=r.money, items=r.items) for r in sheet.rows]
    return _write(owner, sheet.period, specs, [path], sheet.warnings, log)


MONEY_FIELDS = ["accrued", "base", "hourly", "other", "vacation", "sick", "final", "income_tax", "pension", "stamp",
                "insurance", "withheld_other", "paid", "to_pay", "employer", "employer_ns"]


def _write(owner, period, specs, files, warnings, log) -> dict:
    """Месяц компании заменяется целиком."""
    digest = hashlib.sha1(b"".join(Path(f).read_bytes() for f in files)).hexdigest()
    matcher = Matcher(owner)
    objs, new = [], []
    for sp in specs:
        cp, ct, why = matcher.match(sp["key"], sp["name_ru"], sp.get("card", ""))
        if cp is None and sp["name"] != "Без разбивки по сотрудникам":
            new.append(f"{sp['name_ru']} ({why})")
        m = sp["money"]
        objs.append(PayrollLine(
            owner=owner, period=period, counterparty_id=cp, contract_id=ct, person_key=sp["key"],
            tab_no=(sp["tab_no"] or "")[:50], name_orig=sp["name"][:255], name_ru=sp["name_ru"][:255],
            department=(sp["department"] or "")[:100], position=(sp["position"] or "")[:255],
            position_ru=(sp["position_ru"] or "")[:255], contract_type=(sp["contract_type"] or "")[:50],
            items=sp["items"], source_file=", ".join(Path(f).name for f in files)[:255], source_sha1=digest,
            **{f: m.get(f, 0) for f in MONEY_FIELDS}))

    with transaction.atomic():
        removed, _ = PayrollLine.objects.filter(owner=owner, period=period).delete()
        PayrollLine.objects.bulk_create(objs)
        _positions(objs, log)

    acc = sum(o.accrued for o in objs)
    log(f"{owner.name} {period:%m.%Y}: сотрудников {len(objs)}, начислено {acc:,.0f}, "
        f"заменено строк {removed} → {len(objs)}".replace(",", " "))
    for w in warnings:
        log(f"  ⚠ {w}")
    if new:
        log(f"  ⚠ не сопоставлены с контрагентами: {len(new)} — " + "; ".join(sorted(new)))
    return {"period": period, "rows": len(objs), "accrued": acc, "new": sorted(new), "warnings": warnings}


def _positions(objs, log) -> None:
    """Новые должности из ведомости — в справочник; трудовому договору без должности — должность из ведомости."""
    from contracts.models import Contracts
    from .models import Position
    lk = Position.lookup()
    for o in objs:
        raw = " ".join((o.position_ru or o.position or "").split())
        if not raw:
            continue
        if Position.norm(raw) not in lk:
            Position.objects.create(name=raw)
            lk[Position.norm(raw)] = raw
            log(f"  + новая должность в справочнике: {raw}")
        if o.contract_id:
            pos = Position.objects.filter(name=lk[Position.norm(raw)]).first()
            Contracts.objects.filter(pk=o.contract_id, position__isnull=True).update(position=pos)
