# cards/upd_app/upload_man_cost.py

from __future__ import annotations

import re
from collections import OrderedDict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from conns import connect_db


def _to_decimal(value) -> Decimal | None:
    """
    Приводит себестоимость к Decimal:

        2 010,45
        2010.45
        2010,45

    Результат округляется до 2 знаков.
    """

    if value is None:
        return None

    text = (
        str(value)
        .strip()
        .replace("\xa0", "")
        .replace(" ", "")
        .replace(",", ".")
    )

    if not text:
        return None

    try:
        return Decimal(text).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )

    except InvalidOperation:
        return None


def _channel(v):
    """Канал из шаблона: ВБ / Розница / Не распределено. Пустая ячейка — не менять."""
    from .parse_upd import channel_of
    s = _norm(v)
    if not s:
        return None
    # «ВБ / Розница» в одной строке — нельзя: строку нужно разделить на две
    if re.search(r"вб|wb", s) and re.search(r"розниц|ритейл|retail|магазин", s):
        raise ValueError(
            f"Канал «{v}»: в строке должен быть один канал. Если товар ушёл в оба канала — "
            "продублируйте строку и укажите в каждой свой канал и количество.")
    return channel_of(v)


def _qty(v):
    try:
        return Decimal(str(v).replace(",", ".").replace(" ", "").replace("\xa0", ""))
    except (InvalidOperation, TypeError):
        return None


def _norm(v) -> str:
    return " ".join(str(v or "").split()).strip().lower()


def read_man_cost_excel(
    excel_bytes: bytes,
) -> list[dict]:
    """
    Читает шаблон себестоимости (лист «УПД»). Колонки ищутся по шапке:
    ID, Позиция, Артикул, Размер, Себестоимость (за ед.).
    Подходят и старые шаблоны (ID в A, себестоимость в L).
    Пустая себестоимость — строка пропускается.
    """
    import io
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(excel_bytes), read_only=True, data_only=True)
    ws = wb["УПД"] if "УПД" in wb.sheetnames else wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))

    head, cols = None, {}
    for n, r in enumerate(rows[:60]):
        cells = [_norm(v) for v in r]
        if cells and cells[0] == "id" and any("себестоимость" in c for c in cells):
            head = n
            for j, c in enumerate(cells):
                if c == "id":
                    cols.setdefault("id", j)
                elif c == "позиция":
                    cols.setdefault("pos", j)
                elif c.startswith("артикул"):
                    cols.setdefault("sa", j)
                elif c == "размер":
                    cols.setdefault("size", j)
                elif c == "канал":
                    cols.setdefault("channel", j)
                elif c.startswith("кол-во") or c.startswith("количество"):
                    cols.setdefault("qty", j)
                elif c.startswith("себестоимость") and "сумма" not in c:
                    cols.setdefault("cost", j)
            break
    if head is None or "cost" not in cols:
        raise ValueError("Не нашла шапку с колонками «ID» и «Себестоимость» на листе «УПД».")

    get = lambda r, k: r[cols[k]] if k in cols and cols[k] < len(r) else None
    # Повтор ID — строка УПД делится по каналам: в каждой копии свой канал и количество.
    result, empty = [], 0
    for n, r in enumerate(rows[head + 1:], start=head + 2):
        try:
            row_id = int(str(get(r, "id")).strip())
        except (TypeError, ValueError):
            continue                                   # итоги и пустые строки
        cost = _to_decimal(get(r, "cost"))
        try:
            channel = _channel(get(r, "channel")) if "channel" in cols else None
        except ValueError as e:
            raise ValueError(f"Строка Excel {n}, ID {row_id}. {e}") from None
        pos = get(r, "pos")
        result.append({
            "channel": channel,
            "id": row_id,
            "pos": int(pos) if isinstance(pos, (int, float)) else None,
            "sa": _norm(get(r, "sa")),
            "size": _norm(get(r, "size")),
            "qty": _qty(get(r, "qty")) if "qty" in cols else None,
            "man_cost_per_unit": cost,
            "excel_row": n,
        })
    ids = [r["id"] for r in result]
    dup = {i for i in ids if ids.count(i) > 1} if len(ids) != len(set(ids)) else set()
    kept = []
    for r in result:
        if r["id"] in dup:
            kept.append(r)                             # части разделяемой строки — все нужны
        elif r["man_cost_per_unit"] is None and r["channel"] is None:
            empty += 1
        else:
            empty += r["man_cost_per_unit"] is None
            kept.append(r)
    result = kept

    if not result:
        raise ValueError("В файле не заполнены ни себестоимость, ни канал.")
    return result, empty


def upload_man_cost(
    upd_id,
    excel_bytes: bytes,
) -> dict:
    """
    Себестоимость в строки открытого УПД. Строка ищется по ID, а если УПД
    перезагружали и ID сменились — по позиции, артикулу и размеру.
    Строки, не найденные ни так, ни так, — ошибка, ничего не сохраняется.
    """
    upd_id = int(upd_id)
    rows, empty = read_man_cost_excel(excel_bytes)

    with connect_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, upd_pos, upd_sa_name, upd_size, upd_amount_vatless, upd_qty
                FROM public.upd_income_lines
                WHERE upd_document_id = %s
                """,
                (upd_id,),
            )
            lines = cur.fetchall()
            by_id = {int(l[0]): l for l in lines}
            by_pos = {(l[1], _norm(l[2]), _norm(l[3])): l for l in lines}

            updates, missing, by_key = [], [], 0
            groups = OrderedDict()                     # строка УПД → строки Excel
            for r in rows:
                line = by_id.get(r["id"])
                if line is None:
                    line = by_pos.get((r["pos"], r["sa"], r["size"]))
                    by_key += line is not None
                if line is None:
                    missing.append(r["id"])
                    continue
                groups.setdefault(line[0], (line, []))[1].append(r)

            splits, errors = [], []
            for line_id, (line, parts) in groups.items():
                if len(parts) == 1:
                    r = parts[0]
                    updates.append((r["man_cost_per_unit"], line_id, upd_id, line, r["channel"]))
                    continue
                err = _check_split(line, parts, lines)
                if err:
                    errors.append(err)
                else:
                    splits.append((line, parts))

            if missing:
                preview = ", ".join(map(str, missing[:10])) + (", …" if len(missing) > 10 else "")
                raise ValueError(
                    "Excel не соответствует открытому УПД. "
                    f"Не найдены строки с ID: {preview}. Изменения не сохранены."
                )
            if errors:
                preview = "; ".join(errors[:10]) + (f"; и ещё {len(errors) - 10}" if len(errors) > 10 else "")
                raise ValueError(f"Деление строк по каналам: {preview}. Изменения не сохранены.")

            split_lines = 0
            for line, parts in splits:
                split_lines += _apply_split(cur, upd_id, line, parts, lines)
                fam = _family(line, lines)
                f_qty = sum(Decimal(str(l[5] or 0)) for l in fam)
                f_amt = sum(Decimal(str(l[4] or 0)) for l in fam)
                for r in parts:
                    amt = f_amt * r["qty"] / f_qty if f_qty else Decimal("0")
                    updates.append((r["man_cost_per_unit"], None, upd_id,
                                    (None, None, None, None, amt, r["qty"]), r["channel"]))

            cur.executemany(
                """
                UPDATE public.upd_income_lines
                SET man_cost_per_unit = COALESCE(%s, man_cost_per_unit),
                    channel = COALESCE(%s, channel)
                WHERE id = %s AND upd_document_id = %s
                """,
                [(u[0], u[4], u[1], u[2]) for u in updates if u[1] is not None],
            )
        conn.commit()

    priced = [u for u in updates if u[0] is not None and u[3][5] is not None]
    cost = sum((u[0] * Decimal(str(u[3][5] or 0)) for u in priced), Decimal("0"))
    base = sum((Decimal(str(u[3][4] or 0)) for u in priced), Decimal("0"))
    return {
        "updated": len(priced),
        "channels": sum(1 for u in updates if u[4] is not None),
        "split": len(splits),
        "by_key": by_key,
        "empty": empty,
        "total_cost": cost.quantize(Decimal("0.01")),
        "base": base.quantize(Decimal("0.01")),
        "markup": (cost / base - 1) if base else None,
    }


# --- деление строки УПД по каналам -------------------------------------------

_AMOUNTS = ("upd_amount_vatless", "upd_vat_amount", "upd_amount_vatadd")


def _family(line, lines):
    """Строка и её прежние части (та же позиция, артикул, размер) — для повторной загрузки."""
    key = (line[1], _norm(line[2]), _norm(line[3]))
    return [l for l in lines if (l[1], _norm(l[2]), _norm(l[3])) == key]


def _check_split(line, parts, lines):
    label = f"ID {line[0]} ({line[2]}, {line[3]})"
    if any(p["qty"] is None or p["qty"] <= 0 for p in parts):
        return f"{label}: в каждой копии укажите количество"
    if any(p["channel"] is None for p in parts):
        return f"{label}: в каждой копии укажите канал"
    total = sum(Decimal(str(l[5] or 0)) for l in _family(line, lines))
    got = sum(p["qty"] for p in parts)
    if got != total:
        return f"{label}: в копиях {got:g} шт, а в УПД {total:g} шт"
    return None


def _apply_split(cur, upd_id, line, parts, lines):
    """Части строки: первая — в существующую строку, лишние прежние части удаляются,
    недостающие создаются копией. Суммы делятся пропорционально штукам."""
    family = sorted(_family(line, lines), key=lambda l: l[0])
    ids = [l[0] for l in family]
    cur.execute(
        "SELECT SUM(upd_qty), " + ", ".join(f"SUM({c})" for c in _AMOUNTS)
        + " FROM public.upd_income_lines WHERE id = ANY(%s)", (ids,))
    tot = cur.fetchone()
    total_qty = Decimal(str(tot[0] or 0))
    totals = [Decimal(str(v or 0)) for v in tot[1:]]

    cur.execute("""SELECT column_name FROM information_schema.columns
                   WHERE table_schema = 'public' AND table_name = 'upd_income_lines'
                   AND column_name <> 'id'""")
    copy_cols = [r[0] for r in cur.fetchall()]

    left = list(totals)
    for n, p in enumerate(parts):
        last = n == len(parts) - 1
        amounts = left if last else [
            (t * p["qty"] / total_qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) for t in totals]
        if not last:
            left = [a - b for a, b in zip(left, amounts)]
        if n < len(ids):
            pid = ids[n]
        else:
            cols = ", ".join(copy_cols)
            cur.execute(f"INSERT INTO public.upd_income_lines ({cols}) "
                        f"SELECT {cols} FROM public.upd_income_lines WHERE id = %s RETURNING id",
                        (ids[0],))
            pid = cur.fetchone()[0]
        cur.execute(
            "UPDATE public.upd_income_lines SET upd_qty = %s, "
            + ", ".join(f"{c} = %s" for c in _AMOUNTS)
            + ", channel = %s, man_cost_per_unit = COALESCE(%s, man_cost_per_unit)"
            + " WHERE id = %s AND upd_document_id = %s",
            (p["qty"], *amounts, p["channel"], p["man_cost_per_unit"], pid, upd_id))
    extra = ids[len(parts):]
    if extra:
        cur.execute("DELETE FROM public.upd_income_lines WHERE id = ANY(%s)", (extra,))
    return len(parts)
