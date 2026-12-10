# sales/name_translate.py
"""Перевод наименований розничных товаров на русский через Claude (только новые названия)."""
from __future__ import annotations

import json
import re

ARM = re.compile(r"[Ա-֏]")
BATCH = 80

PROMPT = (
    "Ты переводишь наименования товаров магазина одежды и обуви в Армении с армянского на русский. "
    "Переводи кратко, как в товарном справочнике: тип изделия, материал, цвет, назначение. "
    "Бренды, артикулы, размеры, цифры и слова латиницей оставляй как есть. "
    "Если наименование уже на русском или английском — верни его без изменений. "
    "Ответ — только JSON-массив строк той же длины и в том же порядке, без пояснений."
)


def _ask(names: list[str]) -> list[str]:
    from gear.app.daily_sales.assistant import llm
    resp = llm._post({
        "model": llm._model(),
        "max_tokens": 8000,
        "system": PROMPT,
        "messages": [{"role": "user", "content": json.dumps(names, ensure_ascii=False)}],
    })
    text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
    m = re.search(r"\[.*\]", text, re.S)
    out = json.loads(m.group(0)) if m else []
    if len(out) != len(names):
        raise ValueError(f"перевод вернул {len(out)} строк вместо {len(names)}")
    return [str(s).strip()[:500] for s in out]


def translate_new(log=print, redo: bool = False) -> int:
    """Добавляет переводы для названий без перевода. redo — перевести заново всё, кроме ручных правок."""
    from sales.models import RetailSale, RetailSaleName

    known = dict(RetailSaleName.objects.values_list("name", "manual"))
    names = set(RetailSale.objects.exclude(name="").values_list("name", flat=True).distinct())
    todo = sorted(n for n in names if n not in known or (redo and not known[n]))
    if not todo:
        log("Переводы наименований: новых нет")
        return 0

    plain = [n for n in todo if not ARM.search(n)]           # без армянских букв — перевод не нужен
    arm = [n for n in todo if ARM.search(n)]
    _save({n: n for n in plain})
    done = len(plain)
    for i in range(0, len(arm), BATCH):
        part = arm[i:i + BATCH]
        try:
            _save(dict(zip(part, _ask(part))))
            done += len(part)
        except Exception as e:                                 # остаток переведётся при следующей загрузке
            log(f"Переводы наименований: ошибка на пачке {i // BATCH + 1}: {type(e).__name__}: {e}")
            break
    log(f"Переводы наименований: добавлено {done} из {len(todo)}")
    return done


def _save(pairs: dict[str, str]) -> None:
    from sales.models import RetailSaleName
    for name, ru in pairs.items():
        RetailSaleName.objects.update_or_create(name=name, defaults={"name_ru": ru or name})
