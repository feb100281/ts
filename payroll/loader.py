# payroll/loader.py
"""Загрузка расчётных ведомостей в payroll.PayrollLine: месяц компании заменяется целиком."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from pathlib import Path

from django.conf import settings
from django.db import transaction

from .models import Employee, PayrollLine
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


def detect(path: Path) -> str | None:
    return "am_wchess" if am_wchess.is_wchess(path) else None


def load_file(path, owner, log=print) -> dict:
    path = Path(path)
    kind = detect(path)
    if kind is None:
        raise am_wchess.PayrollFileError("формат файла не распознан (ожидается шахматка 1С Армения)")
    sheet = am_wchess.parse(path)
    digest = hashlib.sha1(path.read_bytes()).hexdigest()

    names = {r.name: _ru_part(r.name) for r in sheet.rows}
    poss = {r.position: _ru_part(r.position) for r in sheet.rows}
    tr = _translate([k for k, v in names.items() if not v] + [k for k, v in poss.items() if not v], log)

    emps = {e.person_key: e for e in Employee.objects.filter(owner=owner).exclude(person_key="")}
    objs, new = [], []
    for r in sheet.rows:
        key = person_key(owner, r.social_card, r.name)
        emp = emps.get(key)
        name_ru = names[r.name] or tr.get(r.name, r.name)
        if emp is None:
            new.append(name_ru)
        m = r.money
        objs.append(PayrollLine(
            owner=owner, period=sheet.period, employee=emp, person_key=key, tab_no=r.tab_no[:50],
            name_orig=r.name[:255], name_ru=(emp.name if emp else name_ru)[:255],
            department=r.department[:100], position=r.position[:255],
            position_ru=(poss[r.position] or tr.get(r.position, r.position))[:255],
            contract_type=r.contract_type[:50],
            accrued=m["accrued"], base=m["base"], hourly=m["hourly"], other=m["other"],
            vacation=m["vacation"], sick=m["sick"], final=m["final"],
            income_tax=m["income_tax"], pension=m["pension"], stamp=m["stamp"], insurance=m["insurance"],
            withheld_other=m["withheld_other"], paid=m["paid"], to_pay=m["to_pay"], employer=m["employer"],
            items=r.items, source_file=path.name[:255], source_sha1=digest))

    with transaction.atomic():
        removed, _ = PayrollLine.objects.filter(owner=owner, period=sheet.period).delete()
        PayrollLine.objects.bulk_create(objs)

    acc = sum(o.accrued for o in objs)
    log(f"{owner.name} {sheet.period:%m.%Y}: сотрудников {len(objs)}, начислено {acc:,.0f}, "
        f"заменено строк {removed} → {len(objs)}".replace(",", " "))
    for w in sheet.warnings:
        log(f"  ⚠ {w}")
    if new:
        log(f"  ⚠ новые сотрудники (нет в справочнике): {len(new)} — " + ", ".join(sorted(new)))
    return {"period": sheet.period, "rows": len(objs), "accrued": acc, "new": sorted(new),
            "warnings": sheet.warnings}


def relink(employee: Employee) -> int:
    """Привязать к сотруднику все строки с его ключом и обновить ФИО."""
    if not employee.person_key:
        return 0
    return PayrollLine.objects.filter(owner=employee.owner, person_key=employee.person_key).update(
        employee=employee, name_ru=employee.name)
