# gear/app/retail_sales/config.py
from __future__ import annotations

APP_NAME = "retail_sales_app"
APP_TITLE = "Розничные продажи"

CACHE_SECONDS = 300

COLORS = {
    "dark": "#22312D",
    "accent": "#2F6656",
    "accent_2": "#3C7A67",
    "accent_soft": "#E7F1ED",
    "accent_bg": "#F3F8F6",
    "returns": "#A33A3A",
    "returns_soft": "#FDECEC",
    "cost": "#9AA6A1",
    "blue": "#3B6B8F",
    "amber": "#B45309",
    "border": "#D9DEE2",
    "grid": "#EEF1F0",
    "white": "#FFFFFF",
    "text": "#111827",
    "muted": "#6B7280",
    "page": "#F5F7F8",
}

FONT = "Inter, -apple-system, 'Segoe UI', Roboto, Arial, sans-serif"

PLOTLY_CONFIG = {
    "displaylogo": False,
    "responsive": True,
    "locale": "ru",
    "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"],
}

CURRENCIES = [
    {"label": "AMD", "value": "AMD"},
    {"label": "RUB", "value": "RUB"},
]

GROUPINGS = [
    {"label": "Модель", "value": "model"},
    {"label": "Артикул и размер", "value": "sku"},
    {"label": "Чек", "value": "check"},
    {"label": "День", "value": "day"},
    {"label": "Неделя", "value": "week"},
    {"label": "Месяц", "value": "month"},
]

WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
MONTHS_RU = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
