"""
Разбор банковских выписок Армении.

Форматы (армянская и русская версии банка):
  * AccountStatement.xlsx (Америабанк, Амио) — лист AccountStatementReport;
  * «Տեղեկանք» / «Справка», «Выписка» из системы «Банк-клиент» (АйДи, Ардшин, ВТБ-Армения) —
    XML Spreadsheet 2003 (.xls) или пересохранённый .xlsx.

Результат — Statement: шапка (счёт, валюта, период, остатки) и операции.
Приход — dt, расход — cr (как в выписках РФ). Django не нужен.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

ZERO = Decimal("0.00")

BANK_CODES = {
    "103": "ЦБ АРМЕНИИ", "900": "ЦБ АРМЕНИИ", "115": "АМИО БАНК", "118": "АЙДИ БАНК",
    "151": "АРАРАТБАНК", "157": "АМЕРИАБАНК", "160": "ВТБ-АРМЕНИЯ", "161": "ВТБ-АРМЕНИЯ",
    "163": "АРМЭКОНОМБАНК", "166": "ЭВОКАБАНК", "193": "КОНВЕРС БАНК", "205": "ИНЕКОБАНК",
    "214": "БИБЛОС БАНК", "217": "АРДШИНБАНК", "218": "АРДШИНБАНК", "247": "АРДШИНБАНК",
    "248": "АРДШИНБАНК", "220": "АКБА БАНК", "223": "АРЦАХБАНК", "241": "ЮНИБАНК",
}


# ArmSCII-8: старая 8-битная армянская кодировка. В файле она видна как латиница с умляутами.
_ARMSCII = {0xA2: "և", 0xA3: "։", 0xA4: ")", 0xA5: "(", 0xA6: "»", 0xA7: "«",
            0xA8: "—", 0xA9: ".", 0xAA: "՝", 0xAB: ",", 0xAC: "-", 0xAD: "֊",
            0xAE: "…", 0xAF: "՜", 0xB0: "՛", 0xB1: "՞", 0xFE: "՚"}
for _i in range(38):                                     # Ա/ա … Ֆ/ֆ парами с 0xB2
    _ARMSCII[0xB2 + 2 * _i] = chr(0x0531 + _i)
    _ARMSCII[0xB3 + 2 * _i] = chr(0x0561 + _i)
_ARMSCII_TABLE = {k: v for k, v in _ARMSCII.items()}


def fix_armscii(text):
    """Строку в ArmSCII-8, прочитанную как Latin-1, вернуть армянскими буквами. Нормальный текст — как есть."""
    if not isinstance(text, str) or not text:
        return text
    if any("Ա" <= ch <= "և" for ch in text):  # уже армянский юникод
        return text
    if not any("¢" <= ch <= "þ" for ch in text):
        return text
    return "".join(_ARMSCII_TABLE.get(ord(ch), ch) for ch in text)


class StatementError(ValueError):
    pass


@dataclass
class Row:
    date: date
    doc_number: str
    op_type: str
    dt: Decimal                 # приход
    cr: Decimal                 # расход
    cp_account: str
    cp_name: str
    purpose: str
    dt_eq: Decimal | None = None    # в AMD для валютных счетов, если банк дал эквивалент
    cr_eq: Decimal | None = None
    key: str = ""
    hint: str = ""                  # ручная разметка из файла («Продажа», «Эквайринг»…), если есть


@dataclass
class Statement:
    fmt: str
    bank: str | None
    account: str
    currency: str
    start: date
    finish: date
    bb: Decimal
    eb: Decimal
    rows: list[Row] = field(default_factory=list)
    owner_name: str = ""
    owner_tax_id: str = ""

    @property
    def total_dt(self) -> Decimal:
        return sum((r.dt for r in self.rows), ZERO)

    @property
    def total_cr(self) -> Decimal:
        return sum((r.cr for r in self.rows), ZERO)

    @property
    def balance_gap(self) -> Decimal:
        """Расхождение: вход + приход − расход − исход. Должно быть 0."""
        return self.bb + self.total_dt - self.total_cr - self.eb


# ============================================================
# Хелперы
# ============================================================

def money(text) -> Decimal:
    if text is None:
        return ZERO
    if isinstance(text, (int, float, Decimal)):
        return Decimal(str(text)).quantize(Decimal("0.01"))
    s = re.sub(r"[^\d.\-]", "", str(text).replace(",", ""))
    if s in ("", "-", "."):
        return ZERO
    try:
        return Decimal(s).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise StatementError(f"не сумма: {text!r}") from exc


def to_date(text) -> date | None:
    if text is None:
        return None
    if isinstance(text, date):
        return text
    m = re.match(r"\s*(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", str(text))
    if not m:
        return None
    d, mth, y = (int(x) for x in m.groups())
    if y < 100:
        y += 2000
    try:
        return date(y, mth, d)
    except ValueError:
        return None


def clean(text) -> str:
    return " ".join(str(text or "").replace("\xa0", " ").split())


def bank_by_account(account: str) -> str | None:
    return BANK_CODES.get((account or "")[:3])


def make_keys(account: str, rows: list[Row]) -> None:
    """Ключ операции по содержимому. Одинаковые строки внутри файла различаются порядковым номером."""
    seen: dict[str, int] = {}
    for r in rows:
        base = "|".join([account, r.date.isoformat(), r.doc_number, r.op_type, str(r.dt), str(r.cr),
                         r.cp_account, r.purpose])
        n = seen.get(base, 0)
        seen[base] = n + 1
        r.key = hashlib.sha1(f"{base}|{n}".encode("utf-8")).hexdigest()


# ============================================================
# Формат 1: AccountStatement.xlsx
# ============================================================

RU_AMERIA = {
    "Начала периода": "Ժամանակահատվածի սկիզբ", "Начало периода": "Ժամանակահատվածի սկիզբ",
    "Конец периода": "Ժամանակահատվածի վերջ", "Счет №": "Հաշիվ N", "Счёт №": "Հաշիվ N",
    "Валюта": "Արժույթ", "ИНН": "ՀՎՀՀ",
    "Оборот по дебету": "Ընդհանուր շարժ դեբետով", "Оборот по кредиту": "Ընդհանուր շարժ կրեդիտով",
    "Дата": "Ամսաթիվ", "Док.№": "Փաստ.N", "Тип": "ԳՏ", "Счет": "Հաշիվ", "Детали": "Նպատակ",
    "Кредит": "Մուտք", "Дебет": "Ելք", "Плательщик/Получатель": "Վճարող/Շահառու",
}


def _ru_balance(first: str) -> str:
    if first.startswith("Начальный остаток"):
        return "Սկզբնական մնացորդ"
    if first.startswith("Конечный остаток"):
        return "Վերջնական մնացորդ"
    return first


def parse_ameria(path: Path) -> Statement:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    head: dict[str, list] = {}
    header_idx = None
    data = []
    for row in ws.iter_rows(values_only=True):
        cells = list(row)
        first = clean(cells[0]) if cells else ""
        first = _ru_balance(RU_AMERIA.get(first, first))
        if header_idx is None:
            if first == "Ամսաթիվ":
                cells = [RU_AMERIA.get(clean(c), c) for c in cells]
                header_idx = [clean(c) for c in cells]
                continue
            if first:
                head[first] = [c for c in cells[1:] if c not in (None, "")]
            continue
        if to_date(cells[0]) is None:
            continue                                   # итоги и пустые строки
        data.append(cells)
    wb.close()

    def h(prefix):
        for k, v in head.items():
            if k.startswith(prefix):
                return v
        raise StatementError(f"в шапке нет «{prefix}»")

    account = re.sub(r"\D", "", str(h("Հաշիվ N")[0]))
    acc_row = h("Հաշիվ N")
    st = Statement(
        fmt="ameria", bank=bank_by_account(account), account=account,
        currency=clean(h("Արժույթ")[0]).upper(),
        start=to_date(h("Ժամանակահատվածի սկիզբ")[0]), finish=to_date(h("Ժամանակահատվածի վերջ")[0]),
        bb=money(h("Սկզբնական մնացորդ")[0]), eb=money(h("Վերջնական մնացորդ")[0]),
        owner_name=clean(acc_row[1]) if len(acc_row) > 1 else "",
        owner_tax_id=re.sub(r"\D", "", clean(head.get("ՀՎՀՀ", [""])[0]))[-8:],      # 1200532316 → 00532316
    )
    if header_idx is None:
        # пустая выписка: банк не выводит таблицу операций, если движений не было
        tot = [money(v[0]) for k, v in head.items() if k.startswith("Ընդհանուր շարժ") and v]
        if st.bb == st.eb and tot and all(t == ZERO for t in tot):
            return st
        raise StatementError("не найдена строка заголовков операций")
    col = {name: i for i, name in enumerate(header_idx)}
    need = ["Ամսաթիվ", "Փաստ.N", "ԳՏ", "Հաշիվ", "Նպատակ", "Մուտք", "Ելք", "Վճարող/Շահառու"]
    missing = [n for n in need if n not in col]
    if missing:
        raise StatementError(f"нет колонок: {missing}")
    g = lambda cells, n: cells[col[n]] if col[n] < len(cells) else None
    for cells in data:
        st.rows.append(Row(
            date=to_date(g(cells, "Ամսաթիվ")), doc_number=clean(g(cells, "Փաստ.N")),
            op_type=clean(g(cells, "ԳՏ")), dt=money(g(cells, "Մուտք")), cr=money(g(cells, "Ելք")),
            cp_account=clean(g(cells, "Հաշիվ")), cp_name=clean(g(cells, "Վճարող/Շահառու")),
            purpose=clean(g(cells, "Նպատակ")),
        ))
    # контроль с итогами банка
    tot_cr, tot_dt = head.get("Ընդհանուր շարժ դեբետով"), head.get("Ընդհանուր շարժ կրեդիտով")
    if tot_cr and money(tot_cr[0]) != st.total_cr:
        raise StatementError(f"расход по строкам {st.total_cr} ≠ итог банка {money(tot_cr[0])}")
    if tot_dt and money(tot_dt[0]) != st.total_dt:
        raise StatementError(f"приход по строкам {st.total_dt} ≠ итог банка {money(tot_dt[0])}")
    return st


# ============================================================
# Формат 2: «Банк-клиент» (XML Spreadsheet 2003)
# ============================================================

def _spreadsheetml(path: Path) -> list[list[str]]:
    import io
    from xml.etree import ElementTree as ET

    raw = path.read_bytes()
    # АйДи Банк: русский текст в cp1251 при объявленной ISO-8859-1
    if re.search(rb'encoding="ISO-8859-1"', raw[:200], re.I) and re.search(rb"\xc1\xe0\xed\xea|\xc4\xe0\xf2\xe0", raw):
        raw = re.sub(rb'encoding="ISO-8859-1"', b'encoding="windows-1251"', raw, count=1, flags=re.I)
    ns = "{urn:schemas-microsoft-com:office:spreadsheet}"
    rows = []
    for _, el in ET.iterparse(io.BytesIO(raw)):
        if el.tag != f"{ns}Row":
            continue
        cells, pos = [], 0
        for c in el.findall(f"{ns}Cell"):
            idx = c.get(f"{ns}Index")
            if idx:
                while pos < int(idx) - 1:
                    cells.append("")
                    pos += 1
            d = c.find(f"{ns}Data")
            cells.append(clean(fix_armscii("".join(d.itertext()))) if d is not None else "")
            pos += 1
        rows.append(cells)
        el.clear()
    return rows


def _xlsx_rows(path: Path) -> list[list[str]]:
    """«Банк-клиент», пересохранённый в .xlsx (бывает с лишней колонкой ручной разметки)."""
    import openpyxl

    def cell(v):
        if v is None:
            return ""
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        return clean(fix_armscii(str(v)))

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = [[cell(v) for v in r] for r in wb.worksheets[0].iter_rows(values_only=True)]
    wb.close()
    return rows


RU_BC_HEAD = {"Номер документа": "Փաստաթղթի համար", "Номер": "Համար", "Дата": "Ամսաթիվ",
              "Дебет": "Դեբետ", "Кредит": "Կրեդիտ", "Наиминование": "Շահառու/վճարող",
              "Наименование": "Շահառու/վճարող", "Причина": "Նպատակը", "Назначение": "Նպատակը",
              "Тип": "Տիպ"}
RU_BC_LINE = [("Банк:", "Բանկ:"), ("Клиент:", "Հաճախորդ:"), ("Номер счета:", "Հաշվի համարը:"),
              ("Начальный остаток", "Սկզբնական մնացորդ"), ("Текущий остаток", "Վերջնական մնացորդ"),
              ("Конечный остаток", "Վերջնական մնացորդ")]


def _bank_client_ru(rows: list[list[str]]) -> list[list[str]]:
    """Русская версия «Банк-клиента» → армянские подписи (дальше общий разбор)."""
    out, header_done, currency = [], False, ""
    for r in rows:
        r = list(r)
        nonempty = [c for c in r if c]
        if not header_done and "Номер документа" in r:
            hdr, seen_acc = [], False
            for c in r:
                if c == "Номер счета":
                    hdr.append("" if seen_acc else "Շահառուի/վճարողի հաշիվ")
                    seen_acc = True
                elif c in ("AMD",) or (re.fullmatch(r"[A-Z]{3}", c or "") and hdr and hdr[-1] in ("Դեբետ", "Կրեդիտ")):
                    hdr.append("Համարժեք")
                else:
                    hdr.append(RU_BC_HEAD.get(c, c))
            out.append(hdr)
            header_done = True
            continue
        if not header_done and nonempty:
            first = nonempty[0]
            for ru, hy in RU_BC_LINE:
                if first.startswith(ru):
                    i = r.index(first)
                    r[i] = hy + first[len(ru):]
                    if ru == "Начальный остаток" and len(nonempty) > 1:
                        m = re.search(r"\b([A-Z]{3})\b", nonempty[1])
                        currency = m.group(1) if m else ""
                    if ru == "Номер счета:" and currency == "":
                        pass
                    break
        elif header_done and nonempty and nonempty[0] in ("Текущий остаток", "Конечный остаток"):
            r[r.index(nonempty[0])] = "Վերջնական մնացորդ"
        out.append(r)
    # валюта счёта — из строки начального остатка («0.00  KZT»)
    if currency:
        for r in out:
            for i, c in enumerate(r):
                if c.startswith("Հաշվի համարը:") and not re.search(r"[A-Z]{3}\s*$", c):
                    r[i] = f"{c} {currency}"
    return out


def parse_bank_client(path: Path, rows: list[list[str]] | None = None) -> Statement:
    rows = rows if rows is not None else _spreadsheetml(path)
    if any("Номер документа" in r for r in rows[:40]):
        rows = _bank_client_ru(rows)
    header_at = next((i for i, r in enumerate(rows) if "Փաստաթղթի համար" in r), None)
    if header_at is None:
        raise StatementError("не найдена строка заголовков операций")
    shift = rows[header_at].index("Փաստաթղթի համար")      # пустые колонки слева
    rows = [r[shift:] for r in rows]
    head = [[c for c in r if c] for r in rows[:header_at]]   # в шапке — только непустые ячейки

    bank_name = account = currency = ""
    start = finish = None
    bb = eb = None
    owner = ""
    tail_eb = None
    for r in rows[header_at + 1:]:
        cells = [c for c in r if c]
        if cells and cells[0].startswith("Վերջնական մնացորդ") and len(cells) > 2:
            # «Текущий остаток | дата | 84.85 USD | 30,589.30 AMD | Курс 360.51» — первая сумма с валютой
            amounts = [c for c in cells[1:] if re.fullmatch(r"[-\d,.]+\s+[A-Z]{3}", c)]
            tail_eb = money((amounts[0] if amounts else cells[-1]).split()[0])
    for r in head:
        first = r[0] if r else ""
        m = re.search(r"(\d{2}/\d{2}/\d{2,4})\s*-\s*(\d{2}/\d{2}/\d{2,4})", first)
        if m and start is None:
            start, finish = to_date(m.group(1)), to_date(m.group(2))
        if first.startswith("Բանկ:"):
            bank_name = first
        if first.startswith("Հաճախորդ:"):
            owner = clean(first.split(":", 1)[1])
        if first.startswith("Հաշվի համարը:"):
            m = re.search(r"(\d{10,20})\s*([A-Z]{3})?", first)
            if m:
                account, currency = m.group(1), m.group(2) or ""
        if first.startswith("Սկզբնական մնացորդ") and len(r) > 1:
            bb = money(r[1].split()[0])
            m = re.search(r"\b([A-Z]{3})\b", r[1])
            currency = currency or (m.group(1) if m else "")
        if first.startswith("Վերջնական մնացորդ") and len(r) > 1:
            eb = money(r[1].split()[0])
    if eb is None:
        eb = tail_eb
    if not account or start is None or bb is None or eb is None:
        raise StatementError("в шапке нет счёта, периода или остатков")

    hdr = rows[header_at]
    # две колонки «Համարժեք»: первая — к дебету, вторая — к кредиту
    idx = {}
    for i, name in enumerate(hdr):
        if name == "Համարժեք":
            idx["eq_cr" if "eq_cr" not in idx else "eq_dt"] = i
        else:
            idx.setdefault(name, i)
    need = ["Համար", "Ամսաթիվ", "Դեբետ", "Կրեդիտ", "Շահառուի/վճարողի հաշիվ", "Շահառու/վճարող", "Նպատակը", "Տիպ"]
    missing = [n for n in need if n not in idx]
    if missing:
        raise StatementError(f"нет колонок: {missing}")

    st = Statement(fmt="bank_client", bank=bank_by_account(account), account=account,
                   currency=currency, start=start, finish=finish, bb=bb, eb=eb,
                   owner_name=re.sub(r"\d+$", "", owner).strip(), owner_tax_id=(re.search(r"(\d{8})$", owner) or [None, ""])[1])
    g = lambda r, n: r[idx[n]] if idx[n] < len(r) else ""
    foreign = currency and currency != "AMD"
    hint_col = _hint_column(rows[header_at + 1:], {i for n, i in idx.items() if n and n not in ("Назначение", "Назначения")})
    for r in rows[header_at + 1:]:
        if not r or to_date(g(r, "Ամսաթիվ")) is None or r[0].startswith("("):
            continue
        if g(r, "Դեբետ").startswith("(") or g(r, "Կրեդիտ").startswith("("):
            continue                                   # итог дня: «(1)3,000.00»
        dt, cr = money(g(r, "Կրեդիտ")), money(g(r, "Դեբետ"))
        st.rows.append(Row(
            date=to_date(g(r, "Ամսաթիվ")),
            doc_number=g(r, "Փաստաթղթի համար") or g(r, "Համար"),
            op_type=g(r, "Տիպ"), dt=dt, cr=cr,
            cp_account=g(r, "Շահառուի/վճարողի հաշիվ"), cp_name=g(r, "Շահառու/վճարող").lstrip("*").strip(),
            purpose=g(r, "Նպատակը"),
            dt_eq=money(r[idx["eq_dt"]]) if foreign and "eq_dt" in idx and idx["eq_dt"] < len(r) else None,
            cr_eq=money(r[idx["eq_cr"]]) if foreign and "eq_cr" in idx and idx["eq_cr"] < len(r) else None,
            hint=r[hint_col] if hint_col is not None and hint_col < len(r) else "",
        ))
    return st


_HINT = re.compile(r"^[А-Яа-яЁё][А-Яа-яЁё ,.\-]*$")


def _hint_column(rows: list[list[str]], known: set[int]) -> int | None:
    """Колонка ручной разметки: вне колонок банка, значения — русские слова."""
    best, best_n = None, 0
    width = max((len(r) for r in rows), default=0)
    for i in range(width):
        if i in known:
            continue
        vals = [r[i] for r in rows if i < len(r) and r[i]]
        n = sum(1 for v in vals if _HINT.match(v))
        if vals and n >= len(vals) * 0.5 and n > best_n:
            best, best_n = i, n
    return best


# ============================================================
# Формат 3: касса — карточка счёта 2511 из 1С (Армения)
# ============================================================

CASH_ACCOUNT = "КАССА-2511"
CASH_MARK = re.compile(r"դրամարկղ|счет\s*2511|счёт\s*2511", re.I)
_CASH_OPEN = re.compile(r"Остаток на начало дня\s*-\s*(\d{2}/\d{2}/\d{2,4})")
_CASH_CLOSE = re.compile(r"Остаток на конец дня\s*-\s*(\d{2}/\d{2}/\d{2,4})")
CASH_SALES, CASH_BANK = "2211", "25213"                 # выручка/возвраты; сдача в банк


def is_cash(rows: list[list[str]]) -> bool:
    return any(CASH_MARK.search(c or "") for r in rows[:3] for c in r[:2])


def _cash_purpose(corr: str, incoming: bool, kkm: str, doc: str, comment: str) -> str:
    if corr == CASH_SALES:
        base = "Розничная продажа наличными" if incoming else "Возврат покупателю наличными"
        return f"{base} · ККМ {kkm}" if kkm else base
    if corr == CASH_BANK:
        tail = " · ".join(x for x in (doc, comment) if x)
        return "Инкассация: сдача наличных из кассы в банк" + (f" · {tail}" if tail else "")
    return " · ".join(x for x in (f"Касса, корр. счёт {corr}", comment) if x)


def parse_cash(path: Path, rows: list[list[str]] | None = None) -> list[Statement]:
    """Карточка счёта кассы (2511) за любой период → выписки по месяцам, с остатками на начало и конец.

    Колонки: Дата | Корресп. счет | Наименование | Дебет | Кредит | партнёр Дт | … | партнёр Кт | … | № док. | Комментарий.
    Дебет — приход в кассу, Кредит — расход.
    """
    rows = rows if rows is not None else _xlsx_rows(Path(path))
    opening = None
    close_on, close_bal = None, None
    ops: list[Row] = []
    for r in rows:
        r = list(r) + [""] * (11 - len(r))
        first = r[0]
        m = _CASH_OPEN.match(first)
        if m:
            if opening is None:
                opening = money(r[3])
            continue
        m = _CASH_CLOSE.match(first)
        if m:
            close_on, close_bal = to_date(m.group(1)), money(r[3])
            continue
        d = to_date(first) if re.fullmatch(r"\d{2}/\d{2}/\d{2,4}", first) else None
        if d is None:
            continue
        corr = re.sub(r"\.0$", "", r[1])
        dt, cr = money(r[3]), money(r[4])
        if not dt and not cr:
            continue
        incoming = dt > 0
        partner = r[8] if incoming else r[6]
        doc, comment = r[9], r[10]
        kkm = comment if corr == CASH_SALES else ""
        ops.append(Row(
            date=d, doc_number=doc, op_type=corr, dt=dt, cr=cr,
            cp_account=f"КАССА:{corr}", cp_name=partner or clean(r[2]),
            purpose=_cash_purpose(corr, incoming, kkm, doc, "" if corr == CASH_SALES else comment),
        ))
    if not ops:
        raise StatementError("в файле кассы нет операций")
    if opening is None:
        raise StatementError("в файле кассы нет строки «Остаток на начало дня»")

    months = sorted({(o.date.year, o.date.month) for o in ops})
    out, bal = [], opening
    for y, mth in months:
        part = [o for o in ops if (o.date.year, o.date.month) == (y, mth)]
        start = date(y, mth, 1)
        finish = date(y + (mth == 12), mth % 12 + 1, 1)
        from datetime import timedelta
        finish = finish - timedelta(days=1)
        st = Statement(fmt="cash", bank="КАССА", account=CASH_ACCOUNT, currency="AMD", start=start,
                       finish=finish, bb=bal, eb=ZERO, rows=part)
        st.eb = bal + st.total_dt - st.total_cr
        bal = st.eb
        make_keys(st.account, st.rows)
        out.append(st)
    if close_bal is not None and close_bal != bal:
        raise StatementError(f"касса: остаток по операциям {bal:,} ≠ остаток в файле {close_bal:,} "
                             f"на {close_on:%d.%m.%Y}" if close_on else "касса: остаток не сходится")
    return out


def parse_statements(path: str | Path) -> list[Statement]:
    """Все выписки файла: касса — по месяцам, банковская выписка — одна."""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        rows = _xlsx_rows(path)
        if is_cash(rows):
            return parse_cash(path, rows)
    return [parse_statement(path)]


# ============================================================
# Вход
# ============================================================

def parse_statement(path: str | Path) -> Statement:
    path = Path(path)
    head = path.read_bytes()[:2000]
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        rows = _xlsx_rows(path)
        if is_cash(rows):                                  # касса: весь период одной выпиской
            parts = parse_cash(path, rows)
            st = Statement(fmt="cash", bank="КАССА", account=CASH_ACCOUNT, currency="AMD",
                           start=parts[0].start, finish=parts[-1].finish, bb=parts[0].bb, eb=parts[-1].eb,
                           rows=[r for p in parts for r in p.rows])
            return st
        if any("Տեղեկանք" in c or "Справка" in c or "Выписка" in c or "Быписка" in c
               for r in rows[:5] for c in r) or any("Номер документа" in r for r in rows[:40]):
            st = parse_bank_client(path, rows)
        else:
            st = parse_ameria(path)
    elif b"<?xml" in head or b"<Workbook" in head:
        st = parse_bank_client(path)
    else:
        raise StatementError("неизвестный формат выписки")
    st.currency = {"RUR": "RUB"}.get(st.currency, st.currency)     # старый код рубля в банк-клиенте
    make_keys(st.account, st.rows)
    return st
