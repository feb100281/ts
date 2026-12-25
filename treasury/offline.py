# treasury/offline.py
"""Офлайн-разноска: Excel с неразнесёнными операциями компании и обратная загрузка.

Файл: «Операции» (выбрать договор и статью), «Сплиты», «Новые договоры», «Условия»
(договоры без условий — по умолчанию НДС «по назначению платежа» и начисления «Cash Base начисления»,
для депозитов — «cash based_deposits») и скрытый лист «Списки» для выпадающих списков.
Загрузка меняет только строки, которые на сайте не трогали после выгрузки.
"""
from __future__ import annotations

import io
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal

NEW_SLOTS = 40                      # строк под новые договоры
OPS = "Операции"
SPL = "Сплиты"
NEW = "Новые договоры"
CND = "Условия"
GRP = "По контрагентам"
LST = "Списки"
VAT_DEFAULT = "by_payment"
VAT_LABELS = {"by_payment": "По назначению платежа (Cash Based)", "included": "НДС включён",
              "excluded": "НДС сверху", "exempt": "Без НДС / не облагается", "vat_only": "Только НДС",
              "unknown": "Не задано"}
FN_CASH, FN_DEPOSIT = "Cash Base начисления", "cash based_deposits"     # названия функций в справочнике
ST_DEFAULT = "720001"


# ── подписи для списков и разбор обратно ───────────────────────────────────

def cf_label(code, name):
    return f"{code} {name}"


def contract_label(c) -> str:
    num = c["number"] or "без номера"
    return f"{c['cp']} · {c['title']} № {num} (id {c['id']})"[:250]


def cp_label(cp) -> str:
    return f"{cp['name']} · ИНН {cp['tax_id']}"[:250]


def new_cp_label(cp) -> str:
    return f"{cp['name']} · ИНН {cp['tax_id']} · новый"[:250]


def _cp(v):
    """«Имя · ИНН 7701…[ · новый]» → (ИНН, имя, новый?)."""
    s = str(v or "").strip()
    m = re.match(r"(?:N\d+\s*·\s*)?(.*?)\s*·\s*ИНН\s+(\S+?)(\s*·\s*новый)?\s*$", s)
    return (m.group(2), m.group(1), bool(m.group(3))) if m else None


def _new_cp(v):
    x = _cp(v)
    return (x[0], x[1]) if x else None


def _code(v) -> str | None:
    m = re.match(r"\s*(\d{6})", str(v or ""))
    return m.group(1) if m else None


def _ref(v):
    """«123 · …» → 123, «N3 · …» → 'N3', пусто → None."""
    s = str(v or "").strip()
    if not s:
        return None
    m = re.match(r"(N\d+)\b", s)
    if m:
        return m.group(1)
    m = re.search(r"\(id (\d+)\)\s*$", s)
    if m:
        return int(m.group(1))
    m = re.match(r"(\d+)\b", s)
    return int(m.group(1)) if m else None


def _num(v):
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v).replace(" ", "").replace(",", "."))
    except Exception:
        return None


def _date(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v or "").strip()
    for f in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


# ── данные из базы ─────────────────────────────────────────────────────────

def gather(owner_id: int) -> dict:
    from django.db.models import Count, Q
    from contracts.models import AccuralFn, CfItemAuto, Conditions, Contracts, ContractsTitle
    from corporate.models import COA, CfItems, Owners
    from treasury.models import CfData

    owner = Owners.objects.get(pk=owner_id)
    ops_qs = (CfData.objects.filter(owner_id=owner_id, manual=False, splits__isnull=True)
              .filter(Q(contract__isnull=True) | Q(cfitem__isnull=True))
              .select_related("cp", "cp_final", "contract", "cfitem", "ba").order_by("date", "id"))
    ops = []
    for r in ops_qs:
        cp = r.cp_final or r.cp
        ops.append(dict(id=r.id, date=r.date, dt=r.dt, cr=r.cr, cp_id=cp.id if cp else None,
                        cp=(cp.name if cp else r.cp_bs_name) or "", tax_id=r.tax_id or "",
                        temp=r.temp or "",
                        contract_id=r.contract_id, cfitem_id=r.cfitem_id,
                        contract=str(r.contract) if r.contract_id else "",
                        cfitem=cf_label(r.cfitem.code, r.cfitem.name) if r.cfitem_id else ""))

    contracts = [dict(id=c.id, cp=c.cp.name, cp_id=c.cp_id, title=c.title.title, number=c.number)
                 for c in Contracts.objects.filter(owner_id=owner_id).select_related("cp", "title")
                 .order_by("cp__name", "id")]
    leaf = (CfItems.objects.filter(is_active=True).annotate(nch=Count("children")).filter(nch=0)
            .order_by("code"))
    cfitems = [(i.id, i.code, i.name) for i in leaf]
    coa = [(a.code, a.name) for a in COA.objects.filter(is_active=True).order_by("code")]
    titles = list(ContractsTitle.objects.order_by("title").values_list("title", flat=True))
    fns = list(AccuralFn.objects.order_by("name").values_list("name", flat=True))

    # контрагенты для новых договоров: из неразнесённых операций и из договоров компании
    cp_ids = {o["cp_id"] for o in ops if o["cp_id"]} | {c["cp_id"] for c in contracts}
    from counterparties.models import Counterparty
    cps = [dict(id=x.id, name=x.name, tax_id=x.tax_id)
           for x in Counterparty.objects.filter(id__in=cp_ids).order_by("name")]
    # ИНН из операций, которых нет в справочнике контрагентов: их можно завести прямо в файле
    known = set(Counterparty.objects.values_list("tax_id", flat=True))
    unknown = {}
    for r in ops_qs.filter(cp__isnull=True, cp_final__isnull=True).values_list("tax_id", "cp_bs_name"):
        t, nm = (r[0] or "").strip(), (r[1] or "").strip()
        if t and t not in known and t not in unknown:
            unknown[t] = nm or t
    new_cps = [dict(tax_id=t, name=nm) for t, nm in sorted(unknown.items(), key=lambda kv: kv[1])]

    # подсказки: как раньше разносили этого контрагента (эта компания, потом остальные)
    hist = defaultdict(Counter)
    other = defaultdict(Counter)
    cf_name = {i.id: cf_label(i.code, i.name) for i in CfItems.objects.all()}
    con_name = {c["id"]: contract_label(c) for c in contracts}
    if cp_ids:
        done = (CfData.objects.filter(Q(cp_id__in=cp_ids) | Q(cp_final_id__in=cp_ids))
                .exclude(contract__isnull=True).exclude(cfitem__isnull=True)
                .values_list("owner_id", "cp_id", "cp_final_id", "dt", "contract_id", "cfitem_id"))
        for o, cp, cpf, dt, con, cf in done.iterator():
            key = (cpf or cp, bool(dt))
            if o == owner_id:
                hist[key][(con, cf)] += 1
            else:
                other[key][cf] += 1
    for op in ops:
        key = (op["cp_id"], bool(op["dt"]))
        tip = ""
        if hist.get(key):
            (con, cf), n = hist[key].most_common(1)[0]
            tip = f"Ранее ({n}×): {con_name.get(con, con)} | {cf_name.get(cf, cf)}"
        elif other.get(key):
            cf, n = other[key].most_common(1)[0]
            tip = f"У других компаний ({n}×): {cf_name.get(cf, cf)}"
        op["hint"] = tip

    # договоры без условий — для листа «Условия»
    with_cond = set(Conditions.objects.filter(contract__owner_id=owner_id).values_list("contract_id", flat=True))
    no_cond = [c for c in contracts if c["id"] not in with_cond]

    # контрагент × направление: один договор на контрагента сразу для всех его операций
    groups = {}
    for o in ops:
        key = f"cp:{o['cp_id']}" if o["cp_id"] else (f"inn:{o['tax_id']}" if o["tax_id"] else None)
        if key is None:
            continue
        d = "Приход" if o["dt"] else "Расход"
        g = groups.setdefault((key, d), dict(key=key, dir=d, cp_id=o["cp_id"], cp=o["cp"], tax_id=o["tax_id"], n=0,
                                             s=Decimal(0), sample=o["temp"]))
        g["n"] += 1
        g["s"] += (o["dt"] or o["cr"] or 0)
    # подсказка-шаблон: договор с этим контрагентом у другой компании группы
    tpl = {}
    ids = {g["cp_id"] for g in groups.values() if g["cp_id"]}
    for c in (Contracts.objects.filter(cp_id__in=ids).exclude(owner_id=owner_id)
              .select_related("title", "bs", "pl", "subconto_pl", "owner").order_by("-id")):
        if c.cp_id in tpl:
            continue
        a = CfItemAuto.objects.filter(contract=c).select_related("defaultcfdt", "defaultcfcr").first()
        tpl[c.cp_id] = dict(owner=c.owner.name, title=c.title.title,
                            st=f"{c.bs.code} {c.bs.name}" if c.bs_id else "",
                            pl=f"{c.pl.code} {c.pl.name}" if c.pl_id else "",
                            sub=cf_label(c.subconto_pl.code, c.subconto_pl.name) if c.subconto_pl_id else "",
                            cf_cr=cf_label(a.defaultcfcr.code, a.defaultcfcr.name) if a and a.defaultcfcr_id else "",
                            cf_dt=cf_label(a.defaultcfdt.code, a.defaultcfdt.name) if a and a.defaultcfdt_id else "")
    cp_tax = {x["id"]: x["tax_id"] for x in cps}
    grp_rows = []
    for (key, d), g in sorted(groups.items(), key=lambda kv: (-kv[1]["n"], kv[1]["cp"])):
        t = tpl.get(g["cp_id"]) or {}
        cf = t.get("cf_cr" if d == "Расход" else "cf_dt", "")
        if not cf and g["cp_id"] and other.get((g["cp_id"], d == "Приход")):
            c_id, _n = other[(g["cp_id"], d == "Приход")].most_common(1)[0]
            cf = cf_name.get(c_id, "")
        label = (cp_label(dict(id=g["cp_id"], name=g["cp"], tax_id=cp_tax.get(g["cp_id"], g["tax_id"])))
                 if g["cp_id"] else new_cp_label(dict(tax_id=g["tax_id"], name=g["cp"] or g["tax_id"])))
        grp_rows.append(dict(key=key, label=label, dir=d, n=g["n"], s=g["s"], sample=g["sample"],
                             tip=(f"Как у {t['owner']}: {t['title']}" if t else ""),
                             create="да" if cf else "", title=t.get("title") or ("Договор" if "Договор" in titles else ""),
                             cf=cf, st=t.get("st") or next((f"{c} {n}" for c, n in coa if c == ST_DEFAULT), ""),
                             pl=t.get("pl", ""), sub=t.get("sub", "")))
    return dict(owner=owner.name, owner_id=owner_id, ops=ops, contracts=contracts, cfitems=cfitems, coa=coa,
                titles=titles, fns=fns, cps=cps, new_cps=new_cps, no_cond=no_cond, groups=grp_rows, made=datetime.now())


def default_fn(title: str, fns: list[str]) -> str:
    want = FN_DEPOSIT if "депозит" in (title or "").lower() else FN_CASH
    return want if want in fns else (next((f for f in fns if f.lower() == want), "") or "")


# ── Excel ──────────────────────────────────────────────────────────────────

def build(p: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    green, soft, fill_in = "2F6656", "E7F1ED", "FFF8E1"
    hdr_font = Font(bold=True, color="FFFFFF", size=10)
    hdr_fill = PatternFill("solid", fgColor=green)
    in_fill = PatternFill("solid", fgColor=fill_in)
    wrap = Alignment(wrap_text=True, vertical="top")

    wb = Workbook()
    ls = wb.active
    ls.title = LST
    cf_list = [cf_label(c, n) for _i, c, n in p["cfitems"]]
    con_list = [contract_label(c) for c in p["contracts"]]
    cols = {
        "A": ("Статьи CF", cf_list),
        "C": ("Счета", [f"{c} {n}" for c, n in p["coa"]]),
        "D": ("Типы договоров", p["titles"]),
        "E": ("Контрагенты", [cp_label(x) for x in p["cps"]]
              + [new_cp_label(x) for x in p.get("new_cps", [])]),
        "F": ("Функции начислений", p["fns"]),
        "G": ("Режим НДС", list(VAT_LABELS.values())),
        "H": ("Да/нет", ["да", "нет"]),
    }
    for col, (title, vals) in cols.items():
        ls[f"{col}1"] = title
        for i, v in enumerate(vals, 2):
            ls[f"{col}{i}"] = v
    ls["B1"] = "Договоры"
    for i, v in enumerate(con_list, 2):
        ls[f"B{i}"] = v
    base = len(con_list) + 2
    for k in range(NEW_SLOTS):           # новые договоры попадают в список сами, как только заполнены
        r = k + 2
        ls[f"B{base + k}"] = f'=IF(\'{NEW}\'!B{r}="","",\'{NEW}\'!A{r}&" · "&\'{NEW}\'!B{r})'
    con_end = base + NEW_SLOTS - 1

    def rng(col, n):
        return f"={LST}!${col}$2:${col}${max(n + 1, 2)}"

    def dv(ws, formula, cells):
        v = DataValidation(type="list", formula1=formula, allow_blank=True, showErrorMessage=False)
        ws.add_data_validation(v)
        v.add(cells)

    def header(ws, names, widths, inputs=()):
        ws.append(names)
        for i, (nm, w) in enumerate(zip(names, widths), 1):
            c = ws.cell(1, i)
            c.font, c.alignment = hdr_font, Alignment(wrap_text=True, vertical="center")
            c.fill = PatternFill("solid", fgColor="B45309") if i in inputs else hdr_fill
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.row_dimensions[1].height = 34
        ws.freeze_panes = "B2"

    # Операции
    ws = wb.create_sheet(OPS, 0)
    names = ["id", "Дата", "Приход", "Расход", "Контрагент", "Назначение", "Сейчас: договор", "Сейчас: статья",
             "Подсказка", "ДОГОВОР", "СТАТЬЯ CF", "Комментарий", "_con", "_cf"]
    header(ws, names, [8, 11, 14, 14, 28, 60, 30, 26, 46, 46, 40, 30, 4, 4], inputs=(10, 11, 12))
    for o in p["ops"]:
        ws.append([o["id"], o["date"], float(o["dt"]) if o["dt"] else None, float(o["cr"]) if o["cr"] else None,
                   o["cp"], o["temp"], o["contract"], o["cfitem"], o["hint"], None, None, None,
                   o["contract_id"] or 0, o["cfitem_id"] or 0])
    n = ws.max_row
    for r in range(2, n + 1):
        ws.cell(r, 2).number_format = "DD.MM.YYYY"
        ws.cell(r, 3).number_format = ws.cell(r, 4).number_format = "#,##0.00"
        for c in (6, 9):
            ws.cell(r, c).alignment = wrap
        for c in (10, 11, 12):
            ws.cell(r, c).fill = in_fill
    if n >= 2:
        dv(ws, f"={LST}!$B$2:$B${con_end}", f"J2:J{n}")
        dv(ws, rng("A", len(cf_list)), f"K2:K{n}")
    ws.column_dimensions["M"].hidden = ws.column_dimensions["N"].hidden = True
    ws.auto_filter.ref = f"A1:L{max(n, 2)}"

    # По контрагентам
    ws = wb.create_sheet(GRP, 1)
    header(ws, ["_key", "Контрагент", "Направление", "Операций", "Сумма", "Пример назначения", "Шаблон",
                "СОЗДАТЬ ДОГОВОР", "Тип договора", "Номер", "Статья CF", "Счёт ST", "Счёт PL", "Субконто PL",
                "Функция начислений", "Режим НДС"],
           [4, 40, 11, 10, 16, 50, 30, 12, 22, 12, 36, 28, 28, 34, 22, 28], inputs=tuple(range(8, 17)))
    for g in p.get("groups", []):
        ws.append([g["key"], g["label"], g["dir"], g["n"], float(g["s"]), g["sample"], g["tip"], g["create"],
                   g["title"], None, g["cf"], g["st"], g["pl"], g["sub"], None, None])
    n = ws.max_row
    for r in range(2, n + 1):
        ws.cell(r, 5).number_format = "#,##0.00"
        ws.cell(r, 6).alignment = wrap
        for c in range(8, 17):
            ws.cell(r, c).fill = in_fill
    if n >= 2:
        dv(ws, rng("H", 2), f"H2:H{n}")
        dv(ws, rng("D", len(p["titles"])), f"I2:I{n}")
        dv(ws, rng("A", len(cf_list)), f"K2:K{n}")
        dv(ws, rng("C", len(p["coa"])), f"L2:M{n}")
        dv(ws, rng("A", len(cf_list)), f"N2:N{n}")
        dv(ws, rng("F", len(p["fns"])), f"O2:O{n}")
        dv(ws, rng("G", len(VAT_LABELS)), f"P2:P{n}")
    ws.column_dimensions["A"].hidden = True
    ws.auto_filter.ref = f"A1:P{max(n, 2)}"
    ws["R1"] = ("Быстрый путь: «да» — при загрузке создаётся один договор на контрагента (с условиями Cash Base и "
                "НДС по назначению) и ставится всем его неразнесённым операциям; статья — по направлению. "
                "Строки «Операции», где договор выбран вручную, важнее. Если у контрагента обе строки "
                "(расход и приход) — договор один, статьи для расхода и прихода свои. "
                "«Шаблон» — так этот контрагент оформлен у другой компании, поля уже заполнены по нему.")
    ws["R1"].alignment = wrap
    ws.column_dimensions["R"].width = 60

    # Сплиты
    ws = wb.create_sheet(SPL, 2)
    header(ws, ["id операции", "Приход", "Расход", "ДОГОВОР", "СТАТЬЯ CF", "Назначение строки"],
           [12, 14, 14, 46, 40, 40], inputs=(1, 2, 3, 4, 5, 6))
    for r in range(2, 202):
        for c in range(1, 7):
            ws.cell(r, c).fill = in_fill
    dv(ws, f"={LST}!$B$2:$B${con_end}", "D2:D201")
    dv(ws, rng("A", len(cf_list)), "E2:E201")
    ws["H1"] = "Одна операция — несколько строк с одним id; сумма строк = сумме операции. Например, возврат займа: тело и проценты."
    ws["H1"].alignment = wrap
    ws.column_dimensions["H"].width = 50

    # Новые договоры
    ws = wb.create_sheet(NEW, 3)
    header(ws, ["Код", "КОНТРАГЕНТ", "ТИП ДОГОВОРА", "Номер", "Дата (дд.мм.гггг)", "Статья CF для расхода (Кт)",
                "Статья CF для прихода (Дт)", "Счёт ST", "Счёт PL", "Субконто PL", "Функция начислений", "Режим НДС"],
           [6, 40, 24, 14, 14, 36, 36, 30, 30, 36, 24, 30], inputs=tuple(range(2, 13)))
    for k in range(NEW_SLOTS):
        r = k + 2
        ws.cell(r, 1, f"N{k + 1}")
        for c in range(2, 13):
            ws.cell(r, c).fill = in_fill
    last = NEW_SLOTS + 1
    dv(ws, rng("E", len(p["cps"]) + len(p.get("new_cps", []))), f"B2:B{last}")
    dv(ws, rng("D", len(p["titles"])), f"C2:C{last}")
    dv(ws, rng("A", len(cf_list)), f"F2:G{last}")
    dv(ws, rng("C", len(p["coa"])), f"H2:I{last}")
    dv(ws, rng("A", len(cf_list)), f"J2:J{last}")
    dv(ws, rng("F", len(p["fns"])), f"K2:K{last}")
    dv(ws, rng("G", len(VAT_LABELS)), f"L2:L{last}")
    ws["N1"] = ("Новый договор сразу появляется в списке «ДОГОВОР» на листах «Операции» и «Сплиты» как «N1 · …». "
                f"Контрагент «ИНН … · новый» — его ещё нет в системе, он будет создан при загрузке. "
                "Пустые функция и НДС = «{FN_CASH}» (для депозитов — «{FN_DEPOSIT}») и НДС по назначению платежа. "
                f"Пустой счёт ST = {ST_DEFAULT}.")
    ws["N1"].alignment = wrap
    ws.column_dimensions["N"].width = 60

    # Условия
    ws = wb.create_sheet(CND, 4)
    header(ws, ["id договора", "Договор", "Функция начислений", "Режим НДС", "СОЗДАТЬ УСЛОВИЕ"],
           [11, 60, 26, 32, 16], inputs=(3, 4, 5))
    for c in p["no_cond"]:
        ws.append([c["id"], contract_label(c), default_fn(c["title"], p["fns"]), VAT_LABELS[VAT_DEFAULT], "да"])
    n = ws.max_row
    for r in range(2, n + 1):
        for cc in (3, 4, 5):
            ws.cell(r, cc).fill = in_fill
    if n >= 2:
        dv(ws, rng("F", len(p["fns"])), f"C2:C{n}")
        dv(ws, rng("G", len(VAT_LABELS)), f"D2:D{n}")
        dv(ws, rng("H", 2), f"E2:E{n}")

    ls.sheet_state = "hidden"
    meta = wb.create_sheet("_meta")
    meta["A1"], meta["B1"] = "owner_id", p["owner_id"]
    meta["A2"], meta["B2"] = "made", p["made"].strftime("%Y-%m-%d %H:%M")
    meta["A3"], meta["B3"] = "owner", p["owner"]
    meta.sheet_state = "hidden"
    wb.active = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse(data: bytes) -> dict:
    """Что заполнено в файле — без обращений к базе."""
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), data_only=True)
    meta = {wb["_meta"].cell(r, 1).value: wb["_meta"].cell(r, 2).value for r in range(1, 4)}
    out = dict(owner_id=int(meta["owner_id"]), ops=[], splits=[], new=[], conds=[])
    for r in wb[OPS].iter_rows(min_row=2, values_only=True):
        if not r or r[0] in (None, ""):
            continue
        con, cf, note = _ref(r[9]), _code(r[10]), (r[11] or "")
        if con is None and cf is None:
            continue
        out["ops"].append(dict(id=int(r[0]), contract=con, cf=cf, note=str(note),
                               orig_con=int(r[12] or 0) or None, orig_cf=int(r[13] or 0) or None,
                               incoming=bool(r[2])))
    for r in wb[SPL].iter_rows(min_row=2, values_only=True):
        if not r or r[0] in (None, ""):
            continue
        out["splits"].append(dict(id=int(_num(r[0]) or 0), dt=_num(r[1]), cr=_num(r[2]), contract=_ref(r[3]),
                                  cf=_code(r[4]), temp=str(r[5] or "")))
    for r in wb[NEW].iter_rows(min_row=2, values_only=True):
        if not r or not r[1]:
            continue
        out["new"].append(dict(key=str(r[0]), cp=_cp(r[1]), title=str(r[2] or "").strip(),
                               number=str(r[3] or "").strip() or None, date=_date(r[4]), cf_cr=_code(r[5]),
                               cf_dt=_code(r[6]), st=_code(r[7]), pl=_code(r[8]), sub_pl=_code(r[9]),
                               fn=str(r[10] or "").strip(), vat=str(r[11] or "").strip()))
    out["groups"] = []
    if GRP in wb.sheetnames:
        for r in wb[GRP].iter_rows(min_row=2, values_only=True):
            if not r or not r[0] or str(r[7] or "").strip().lower() != "да":
                continue
            out["groups"].append(dict(key=str(r[0]), label=str(r[1] or ""), dir=str(r[2] or ""),
                                      title=str(r[8] or "").strip(), number=str(r[9] or "").strip() or None,
                                      cf=_code(r[10]), st=_code(r[11]), pl=_code(r[12]), sub_pl=_code(r[13]),
                                      fn=str(r[14] or "").strip(), vat=str(r[15] or "").strip()))
    for r in wb[CND].iter_rows(min_row=2, values_only=True):
        if not r or not r[0]:
            continue
        if str(r[4] or "").strip().lower() != "да":
            continue
        out["conds"].append(dict(contract=int(r[0]), fn=str(r[2] or "").strip(), vat=str(r[3] or "").strip()))
    return out


# ── загрузка в базу ────────────────────────────────────────────────────────

def apply(p: dict, owner_id: int) -> dict:
    """Создаёт договоры и условия, проставляет договоры, статьи и сплиты. Всё или ничего."""
    from django.db import transaction
    from django.db.models import Q
    from contracts.models import AccuralFn, CfItemAuto, Conditions, Contracts, ContractsTitle
    from corporate.models import COA, CfItems
    from counterparties.models import Counterparty
    from treasury.models import CfData, CfSplits

    if p["owner_id"] != owner_id:
        raise ValueError("Файл выгружен для другой компании.")
    rep = dict(contracts=0, conds=0, ops=0, splits=0, cps=0, skipped=[], errors=[])
    cf_by_code = {c.code: c for c in CfItems.objects.all()}
    coa_by_code = {a.code: a for a in COA.objects.all()}
    fn_by_name = {f.name: f for f in AccuralFn.objects.all()}
    fn_lower = {k.lower(): v for k, v in fn_by_name.items()}
    vat_by_label = {v: k for k, v in VAT_LABELS.items()}
    own = set(Contracts.objects.filter(owner_id=owner_id).values_list("id", flat=True))

    def fn_for(name, title):
        if name:
            return fn_by_name.get(name) or fn_lower.get(name.lower())
        want = FN_DEPOSIT if "депозит" in (title or "").lower() else FN_CASH
        return fn_by_name.get(want) or fn_lower.get(want)

    def cond(contract, fn_name, vat_label, title):
        fn = fn_for(fn_name, title)
        vat = vat_by_label.get(vat_label, VAT_DEFAULT)
        Conditions.objects.create(contract=contract, fn=fn, vat_mode=vat, date_start=contract.date)

    with transaction.atomic():
        new_ids = {}
        for n in p["new"]:
            where = f"«{NEW}», {n['key']}"
            cp = None
            if n["cp"]:
                tax, nm, is_new = n["cp"]
                cp = Counterparty.objects.filter(tax_id=tax).first()
                if cp is None and is_new:
                    cp = Counterparty.objects.create(tax_id=tax, name=nm)
                    rep["cps"] += 1
                if cp is not None:
                    CfData.objects.filter(owner_id=owner_id, tax_id=tax, cp__isnull=True).update(cp=cp)
            title = ContractsTitle.objects.filter(title=n["title"]).first()
            if not cp or not title:
                rep["errors"].append(f"{where}: не выбран контрагент или тип договора — договор не создан")
                continue
            c = Contracts.objects.create(
                title=title, number=n["number"], date=n["date"], owner_id=owner_id, cp=cp,
                bs=coa_by_code.get(n["st"] or ST_DEFAULT), pl=coa_by_code.get(n["pl"]) if n["pl"] else None,
                subconto_pl=cf_by_code.get(n["sub_pl"]) if n["sub_pl"] else None)
            if n["cf_cr"] or n["cf_dt"]:
                CfItemAuto.objects.create(contract=c, defaultcfcr=cf_by_code.get(n["cf_cr"]),
                                          defaultcfdt=cf_by_code.get(n["cf_dt"]))
            cond(c, n["fn"], n["vat"], n["title"])
            new_ids[n["key"]] = c.id
            own.add(c.id)
            rep["contracts"] += 1
            rep["conds"] += 1

        for x in p["conds"]:
            if x["contract"] not in own or Conditions.objects.filter(contract_id=x["contract"]).exists():
                continue
            c = Contracts.objects.select_related("title").get(pk=x["contract"])
            cond(c, x["fn"], x["vat"], c.title.title)
            rep["conds"] += 1

        def contract_id(ref):
            return new_ids.get(ref) if isinstance(ref, str) else ref

        auto = {}

        def default_cf(con_id, incoming):
            if con_id not in auto:
                a = CfItemAuto.objects.filter(contract_id=con_id, regex__isnull=True).first() \
                    or CfItemAuto.objects.filter(contract_id=con_id).first()
                auto[con_id] = (a.defaultcfdt_id, a.defaultcfcr_id) if a else (None, None)
            return auto[con_id][0 if incoming else 1]

        split_ids = {s["id"] for s in p["splits"]}
        for o in p["ops"]:
            if o["id"] in split_ids:
                continue                                     # эта операция разносится сплитами
            row = CfData.objects.select_for_update().filter(pk=o["id"], owner_id=owner_id).first()
            if row is None:
                rep["skipped"].append(f"{o['id']}: операции больше нет")
                continue
            if row.manual or row.contract_id != o["orig_con"] or row.cfitem_id != o["orig_cf"]:
                rep["skipped"].append(f"{o['id']}: на сайте изменили после выгрузки — не трогала")
                continue
            con = contract_id(o["contract"])
            if o["contract"] is not None and (con is None or con not in own):
                rep["errors"].append(f"{o['id']}: договор «{o['contract']}» не найден у этой компании")
                continue
            cf_id = cf_by_code[o["cf"]].id if o["cf"] in cf_by_code else None
            if o["cf"] and cf_id is None:
                rep["errors"].append(f"{o['id']}: статьи {o['cf']} нет в справочнике")
                continue
            if con and cf_id is None:
                cf_id = default_cf(con, o["incoming"])
            if con:
                row.contract_id = con
                if not row.cp_final_id:
                    row.cp_final_id = Contracts.objects.values_list("cp_id", flat=True).get(pk=con)
            if cf_id:
                row.cfitem_id = cf_id
            row.manual = True
            row.save(update_fields=["contract", "cfitem", "cp_final", "manual"])
            rep["ops"] += 1

        # «По контрагентам»: один договор на контрагента и всем его неразнесённым операциям
        by_key = defaultdict(list)
        for g in p.get("groups", []):
            by_key[g["key"]].append(g)
        for key, rows in by_key.items():
            first = next((g for g in rows if g["dir"] == "Расход"), rows[0])
            kind, val = key.split(":", 1)
            if kind == "cp":
                cp = Counterparty.objects.filter(pk=int(val)).first()
            else:
                nm = (_new_cp(first["label"]) or (val, val))[1]
                cp, made = Counterparty.objects.get_or_create(tax_id=val, defaults={"name": nm})
                if made:
                    rep["cps"] += 1
                CfData.objects.filter(owner_id=owner_id, tax_id=val, cp__isnull=True).update(cp=cp)
            title = ContractsTitle.objects.filter(title=first["title"]).first()
            if not cp or not title:
                rep["errors"].append(f"«{GRP}», {first['label']}: нет контрагента или типа договора — пропущено")
                continue
            cf_dir = {g["dir"]: cf_by_code.get(g["cf"]) for g in rows if g["cf"]}
            c = Contracts.objects.create(
                title=title, number=first["number"], date=None, owner_id=owner_id, cp=cp,
                bs=coa_by_code.get(first["st"] or ST_DEFAULT), pl=coa_by_code.get(first["pl"]) if first["pl"] else None,
                subconto_pl=cf_by_code.get(first["sub_pl"]) if first["sub_pl"] else None)
            if cf_dir:
                CfItemAuto.objects.create(contract=c, defaultcfcr=cf_dir.get("Расход"), defaultcfdt=cf_dir.get("Приход"))
            cond(c, first["fn"], first["vat"], first["title"])
            rep["contracts"] += 1
            rep["conds"] += 1
            own.add(c.id)
            with_splits = CfSplits.objects.values("transaction_id")
            ids = list(CfData.objects.filter(owner_id=owner_id, contract__isnull=True, manual=False)
                       .filter(Q(cp_id=cp.id) | Q(cp_final_id=cp.id))
                       .exclude(id__in=with_splits).exclude(id__in=split_ids).values_list("id", flat=True))
            for row in CfData.objects.select_for_update().filter(id__in=ids):
                cf = cf_dir.get("Приход" if row.dt else "Расход")
                row.contract_id, row.manual = c.id, True
                if not row.cp_final_id:
                    row.cp_final_id = cp.id
                if cf and not row.cfitem_id:
                    row.cfitem_id = cf.id
                row.save(update_fields=["contract", "cfitem", "cp_final", "manual"])
                rep["ops"] += 1

        by_op = defaultdict(list)
        for s in p["splits"]:
            by_op[s["id"]].append(s)
        for op_id, parts in by_op.items():
            row = CfData.objects.select_for_update().filter(pk=op_id, owner_id=owner_id).first()
            if row is None:
                rep["errors"].append(f"Сплит {op_id}: операции нет у этой компании")
                continue
            if row.splits.exists():
                rep["skipped"].append(f"Сплит {op_id}: сплиты уже есть — не трогала")
                continue
            total = sum((s["dt"] or 0) + (s["cr"] or 0) for s in parts)
            need = (row.dt or 0) + (row.cr or 0)
            if abs(total - need) > Decimal("0.01"):
                rep["errors"].append(f"Сплит {op_id}: сумма строк {total} ≠ сумме операции {need}")
                continue
            bad = [s["contract"] for s in parts if s["contract"] is not None and contract_id(s["contract"]) not in own]
            bad += [s["cf"] for s in parts if s["cf"] and s["cf"] not in cf_by_code]
            if bad:
                rep["errors"].append(f"Сплит {op_id}: не найдены договор или статья {bad} — сплит не создан")
                continue
            incoming = bool(row.dt)
            for s in parts:
                con = contract_id(s["contract"])
                amt = (s["dt"] or 0) + (s["cr"] or 0)
                CfSplits.objects.create(transaction=row, dt=amt if incoming else None, cr=None if incoming else amt,
                                        temp=s["temp"] or None, contract_id=con,
                                        cfitem=cf_by_code.get(s["cf"]) if s["cf"] else None)
                rep["splits"] += 1
            row.manual = True
            row.save(update_fields=["manual"])
    return rep
