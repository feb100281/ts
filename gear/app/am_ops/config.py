from __future__ import annotations

from ..retail_sales.config import COLORS, FONT, MONTHS_RU, PLOTLY_CONFIG, WEEKDAYS  # noqa: F401

APP_NAME = "am_ops_app"
APP_TITLE = "Армения · оперативные продажи"
P = "ao"                       # префикс id компонентов

VAT = 0.20                     # НДС Армении: суммы чеков с НДС, выручка в дашборде — без
SIG_EVERY = 20                 # секунд между проверками, не было ли новой загрузки

DIMS = [
    ("brand", "Бренд"), ("tg", "TG"), ("tg_plus", "TG+"), ("division", "Division"), ("gender", "Gender"),
    ("gender_plus", "Gender+"), ("category", "Main / Acc & U"), ("product_category", "Категория 1С"),
    ("collection", "Коллекция"), ("country", "Страна"), ("color", "Цвет"),
]
DIM_LABEL = dict(DIMS)
SLICERS = ["brand", "tg", "division", "gender", "collection"]     # фильтры в шапке

PAY_LABELS = {"cash": "Наличные", "card": "Карта", "idram": "Idram", "certificate": "Сертификат",
              "bonus": "Бонусы", "other": "Другое"}
PAY_COLORS = {"cash": "#2F6656", "card": "#3B6B8F", "idram": "#B45309", "certificate": "#7C5CA8",
              "bonus": "#9AA6A1", "other": "#C9A227"}

PRESETS = [
    {"label": "Последний день", "value": "day"}, {"label": "7 дней", "value": "w"},
    {"label": "Этот месяц", "value": "mtd"}, {"label": "Прошлый месяц", "value": "pm"},
    {"label": "3 мес.", "value": "q"}, {"label": "12 мес.", "value": "y"}, {"label": "Всё", "value": "all"},
]

STOCK_STATUS = [
    {"label": "Все", "value": "all"}, {"label": "Заканчивается", "value": "low"},
    {"label": "Нет в наличии", "value": "out"}, {"label": "Залежалось", "value": "dead"},
]
LOW_DAYS = 14                  # «заканчивается»: остатка меньше чем на 14 дней продаж
DEAD_DAYS = 90                 # «залежалось»: есть остаток, продаж нет 90 дней
