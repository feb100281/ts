# gear/app/payroll/config.py
from __future__ import annotations

from ..retail_sales.config import COLORS, FONT, MONTHS_RU, PLOTLY_CONFIG  # noqa: F401

APP_NAME = "payroll_app"
APP_TITLE = "Зарплата"
SIG_EVERY = 15                     # секунд между проверками, не изменились ли ведомости

GROUPINGS = [
    {"label": "Сотрудник", "value": "person"},
    {"label": "Месяц", "value": "month"},
    {"label": "Подразделение", "value": "dept"},
    {"label": "Должность", "value": "position"},
    {"label": "Все строки", "value": "rows"},
]

# суммы строки ведомости: поле → подпись
MONEY = {
    "fot": "ФОТ (начислено + взносы работодателя)",
    "accrued": "Начислено",
    "net": "На руки",
    "taxes": "Налоги и взносы",
    "income_tax": "Подоходный налог",
    "pension": "Пенсионный взнос",
    "stamp": "Гербовый взнос",
    "insurance": "Страховой взнос",
    "employer": "Взносы работодателя",
    "base": "Оклад",
    "hourly": "Почасовая и надбавки",
    "other": "Прочие доплаты",
    "vacation": "Отпускные",
    "sick": "Больничные",
    "final": "Окончательный расчёт",
    "paid": "Выплачено в месяце",
    "to_pay": "К выплате",
}
