# ts_bot/sections.py
"""Разделы бота: кнопка меню, название, что внутри. Права выдаются по разделам."""
from __future__ import annotations

# ключ, кнопка меню (None — без кнопки), название, описание
SECTIONS = [
    ("summary", "☀️ Сводка", "Сводка", "утренняя сводка продаж по кнопке"),
    ("mail", None, "Утренняя рассылка", "сводка приходит сама каждый день в 7:30 МСК, по понедельникам — итоги недели"),
    ("alerts", None, "Сигналы днём", "предупреждения: продажи ниже обычного, закончился хит, касса больше лимита"),
    ("sales", "📊 Продажи", "Продажи", "выручка, чеки, маржа за любой период, график и Excel"),
    ("assort", "🏷 Бренды и категории", "Бренды и категории", "бренды, TG, коллекции, Division, Gender"),
    ("stock", "📦 Остатки товара", "Остатки товара", "на сколько хватит, что заканчивается и залежалось"),
    ("sellers", "👤 Продавцы", "Продавцы", "выручка, средний чек, ручные скидки"),
    ("pay", "💳 Оплаты в чеках", "Оплаты в чеках", "наличные, карта, Idram по дням"),
    ("bank", "🏦 Деньги на счетах", "Деньги на счетах", "финансы: остатки на счетах и в кассе на дату"),
    ("moves", "💸 Движение денег", "Движение денег", "финансы: поступления и списания по статьям"),
    ("loans", "🤝 Займы", "Займы", "финансы: суммы, ставки, сроки, остатки"),
    ("manpack", "📒 Продажи для мен пака", "Продажи для мен пака", "продажи из загруженного файла 1С по месяцам"),
]
KEYS = [s[0] for s in SECTIONS]
BUTTON = {s[0]: s[1] for s in SECTIONS if s[1]}
BUTTON_KEY = {s[1]: s[0] for s in SECTIONS if s[1]}
TITLE = {s[0]: s[2] for s in SECTIONS}
ABOUT = {s[0]: s[3] for s in SECTIONS}
FINANCE = {"bank", "moves", "loans", "manpack"}
PRESETS = {
    "sales": [k for k in KEYS if k not in FINANCE],
    "all": list(KEYS),
}
PRESET_TITLE = {"sales": "продажи (без финансов)", "all": "всё, включая финансы"}
ADMIN_BUTTON = "⚙️ Администрирование"


def parse(value) -> list:
    return [k for k in str(value or "").split(",") if k in KEYS]


def label(keys) -> str:
    keys = set(keys)
    for p in ("all", "sales"):
        if keys == set(PRESETS[p]):
            return PRESET_TITLE[p]
    return f"выборочно: {len(keys)} из {len(KEYS)}"


def menu_rows(keys, admin: bool) -> list[list[str]]:
    btns = [BUTTON[k] for k in KEYS if k in BUTTON and (admin or k in keys)]
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    if admin:
        rows.append([ADMIN_BUTTON])
    return rows

# строки открытки-приглашения: что увидит сотрудник
CARD = {"summary": "Сводка за день с выводами", "sales": "Продажи, бренды, продавцы, оплаты",
        "stock": "Остатки товара", "bank": "Деньги на счетах и в кассе", "moves": "Движение денег по статьям",
        "loans": "Займы: суммы, ставки, сроки", "manpack": "Продажи для мен пака"}
CARD_ORDER = list(CARD)
CARD_KEYS = {"summary": {"summary", "mail"}, "sales": {"sales", "assort", "sellers", "pay"}, "stock": {"stock"},
             "bank": {"bank"}, "moves": {"moves"}, "loans": {"loans"}, "manpack": {"manpack"}}
