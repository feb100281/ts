"""Выписка 1С (1CClientBankExchange) с несколькими счетами: основной счёт и разбивка по счетам.

Банк выгружает в один файл все счета клиента (например, рублёвый и пустые валютные). Основной счёт —
тот, по которому есть платёжки; разбивка — отдельный файл на каждый счёт с движением.
Модуль без Django и pandas (используется и кнопкой раскладки на маке).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Section:
    account: str
    lines: list[str]
    values: dict = field(default_factory=dict)

    def num(self, key) -> float:
        try:
            return float((self.values.get(key) or "0").replace(",", "."))
        except ValueError:
            return 0.0

    @property
    def moved(self) -> bool:
        return any(self.num(k) for k in ("НачальныйОстаток", "ВсегоПоступило", "ВсегоСписано", "КонечныйОстаток"))


@dataclass
class Parsed:
    head: list[str]
    sections: list[Section]
    docs: list[tuple[dict, list[str]]]

    def docs_of(self, account: str) -> list[tuple[dict, list[str]]]:
        keys = ("ПлательщикСчет", "ПлательщикРасчСчет", "ПолучательСчет", "ПолучательРасчСчет")
        return [(d, ls) for d, ls in self.docs if account in {d.get(k) for k in keys}]

    def main(self) -> Section | None:
        """Счёт с наибольшим числом платёжек; без платёжек — первый с остатком или оборотом; иначе первый."""
        if not self.sections:
            return None
        return max(self.sections, key=lambda s: (len(self.docs_of(s.account)), s.moved, -self.sections.index(s)))


def parse(lines: list[str]) -> Parsed:
    head, sections, docs = [], [], []
    sec = doc = None
    for raw in lines:
        line = raw.rstrip("\r\n")
        s = line.strip()
        if s == "СекцияРасчСчет":
            sec = Section("", [line])
            continue
        if sec is not None:
            sec.lines.append(line)
            if s == "КонецРасчСчет":
                sec.account = sec.values.get("РасчСчет", "")
                sections.append(sec)
                sec = None
            elif "=" in s:
                k, v = s.split("=", 1)
                sec.values[k.strip()] = v.strip()
            continue
        if s.startswith("СекцияДокумент"):
            doc = ({}, [line])
            continue
        if doc is not None:
            doc[1].append(line)
            if s == "КонецДокумента":
                docs.append(doc)
                doc = None
            elif "=" in s:
                k, v = s.split("=", 1)
                doc[0][k.strip()] = v.strip()
            continue
        if s and s != "КонецФайла":
            head.append(line)
    return Parsed(head, sections, docs)


def split(p: Parsed) -> dict[str, str]:
    """Счёт → текст отдельной выписки (только счета с платёжками, остатком или оборотом)."""
    out = {}
    for s in p.sections:
        docs = p.docs_of(s.account)
        if not docs and not s.moved:
            continue
        head = [ln for ln in p.head if not ln.strip().startswith("РасчСчет=")]
        head.append(f"РасчСчет={s.account}")
        body = head + s.lines + [ln for _, ls in docs for ln in ls] + ["КонецФайла"]
        out[s.account] = "\r\n".join(body) + "\r\n"
    return out


def own_bank(p: Parsed, account: str) -> str:
    """Название банка счёта — из платёжек (сторона, где этот счёт)."""
    for d, _ in p.docs_of(account):
        for side in ("Плательщик", "Получатель"):
            if account in (d.get(f"{side}Счет"), d.get(f"{side}РасчСчет")):
                name = d.get(f"{side}Банк1") or ""
                if name:
                    return name
    return ""
