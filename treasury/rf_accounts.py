"""Российские выписки 1С: счёт, которого ещё нет в справочнике, заводится по данным из самой выписки.

Компания ищется по ИНН владельца счёта (её заводят вручную); банк — по БИК (новый — создаётся);
балансовый счёт — в группе банковских счетов, как у армянских счетов.
"""
from __future__ import annotations

from pathlib import Path

CUR_BY_CODE = {"810": "RUB", "643": "RUB", "840": "USD", "978": "EUR", "156": "CNY", "398": "KZT",
               "051": "AMD", "933": "BYN", "949": "TRY", "784": "AED"}


def _docs(path) -> tuple[list[dict], dict]:
    from utils.bsparsers.bsparser import bs_decode
    docs, head, cur = [], {}, None
    for line in bs_decode(str(path)):
        line = line.strip()
        if line.startswith("СекцияДокумент"):
            cur = {}
            continue
        if line == "КонецДокумента":
            if cur is not None:
                docs.append(cur)
            cur = None
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            (cur if cur is not None else head)[k.strip()] = v.strip()
    return docs, head


def owner_info(path, account: str) -> dict | None:
    """ИНН, название, банк и БИК владельца счёта — из платёжек выписки."""
    if Path(str(path)).suffix.lower() == ".xlsx":
        return None
    docs, head = _docs(path)
    if "1CClientBankExchange" not in "".join(head.keys()) and not docs:
        return None
    for d in docs:
        for side in ("Плательщик", "Получатель"):
            if account in (d.get(f"{side}Счет"), d.get(f"{side}РасчСчет")):
                inn = (d.get(f"{side}ИНН") or "").strip()
                if inn:
                    return {"inn": inn, "name": d.get(f"{side}1") or d.get(side) or "",
                            "bank": d.get(f"{side}Банк1") or "", "bik": (d.get(f"{side}БИК") or "").strip()}
    return None


def ensure_account(path, account: str, log=print):
    """BankAccount по номеру; нет — завести по данным выписки. None — если компания не найдена."""
    from corporate.models import Bank, BankAccount, Owners
    from utils.bsparsers.am.loader import ensure_bs_acc
    if not account:
        return None
    ba = BankAccount.objects.select_related("corporate", "bank").filter(account=account).first()
    if ba:
        return ba
    info = owner_info(path, account)
    if not info:
        log(f"счёт {account} не заведён, и в выписке нет платёжек с ИНН владельца — заведите счёт вручную")
        return None
    owner = Owners.objects.filter(inn=info["inn"]).first()
    if owner is None:
        log(f"счёт {account}: компании с ИНН {info['inn']} ({info['name']}) нет в справочнике — заведите компанию "
            f"и загрузите выписку ещё раз")
        return None
    bank = Bank.objects.filter(bik=info["bik"]).first() if info["bik"] else None
    if bank is None and info["bik"]:
        bank = Bank.objects.create(name=info["bank"] or f"Банк {info['bik']}", bik=info["bik"], country="RU")
        log(f"+ новый банк: {bank.name}, БИК {bank.bik}")
    cur = CUR_BY_CODE.get(account[5:8], "RUB")
    ba = BankAccount.objects.create(corporate=owner, bank=bank, account=account, currency=cur, is_active=True)
    log(f"+ новый счёт: {owner.name}, {bank.name if bank else '—'} {cur} {account}")
    try:
        ensure_bs_acc(ba, log=lambda m: log(m.strip()))
    except Exception as exc:                      # балансовый счёт можно назначить вручную
        log(f"балансовый счёт не назначен: {exc}")
    return BankAccount.objects.select_related("corporate", "bank").get(pk=ba.pk)


def group_inns() -> list[str]:
    """ИНН российских компаний группы — для пометки внутригрупповых операций."""
    from corporate.models import Owners
    inns = [i for i in Owners.objects.filter(country="RU").values_list("inn", flat=True) if i]
    return inns or ["9719052621"]
