# gear/app/payroll/export.py
"""Отчёт по зарплате в Excel — в оформлении управленческого пакета."""
from __future__ import annotations

import io

import pandas as pd

from ..retail_sales.export import _table

MONTH_COLS = [
    ("period", "Месяц", "month"), ("people", "Сотрудников", "int"), ("fot", "ФОТ", "money"),
    ("accrued", "Начислено", "money"), ("net", "На руки", "money"), ("income_tax", "Подоходный налог", "money"),
    ("pension", "Пенсионный взнос", "money"), ("stamp", "Гербовый взнос", "money"),
    ("insurance", "Страховой взнос", "money"), ("employer", "Взносы работодателя", "money"),
    ("vacation", "Отпускные", "money"), ("sick", "Больничные", "money"), ("final", "Окончательный расчёт", "money"),
    ("avg", "Средняя начисленная", "money"),
]
PERSON_COLS = [
    ("name", "Сотрудник", "text"), ("company", "Компания", "text"), ("department", "Подразделение", "text"),
    ("position_ru", "Должность", "text"), ("months", "Месяцев", "int"), ("fot", "ФОТ", "money"),
    ("accrued", "Начислено", "money"), ("net", "На руки", "money"), ("income_tax", "Подоходный налог", "money"),
    ("taxes", "Налоги и взносы", "money"), ("vacation", "Отпускные", "money"), ("sick", "Больничные", "money"),
    ("avg", "Средняя в месяц", "money"), ("first", "Первый месяц", "month"), ("last", "Последний месяц", "month"),
]
ROW_COLS = [
    ("period", "Месяц", "month"), ("company", "Компания", "text"), ("department", "Подразделение", "text"),
    ("name", "Сотрудник", "text"), ("position_ru", "Должность", "text"), ("accrued", "Начислено", "money"),
    ("base", "Оклад", "money"), ("hourly", "Почасовая и надбавки", "money"), ("other", "Прочие доплаты", "money"),
    ("vacation", "Отпускные", "money"), ("sick", "Больничные", "money"), ("final", "Окончательный расчёт", "money"),
    ("income_tax", "Подоходный налог", "money"), ("pension", "Пенсионный взнос", "money"),
    ("stamp", "Гербовый взнос", "money"), ("insurance", "Страховой взнос", "money"),
    ("employer", "Взносы работодателя", "money"), ("net", "На руки", "money"), ("paid", "Выплачено в месяце", "money"),
    ("to_pay", "К выплате", "money"),
]


def build(months: pd.DataFrame, people: pd.DataFrame, rows: pd.DataFrame, subtitle: str, cur: str) -> bytes:
    import openpyxl
    from gear.management.commands import mp
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    _table(wb, mp, "По месяцам", f"Зарплата по месяцам, {cur}", subtitle, MONTH_COLS, months)
    _table(wb, mp, "По сотрудникам", f"Зарплата по сотрудникам, {cur}", subtitle, PERSON_COLS, people)
    _table(wb, mp, "Строки ведомостей", f"Строки ведомостей, {cur}", subtitle, ROW_COLS, rows, freeze=4)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


NOPOS_COLS = [("company", "Компания", "text"), ("name", "Сотрудник", "text"), ("name_orig", "ФИО в ведомости", "text"),
              ("last", "Последний месяц", "month"), ("has_contract", "Трудовой договор", "text"),
              ("position_new", "Должность", "text")]


def build_nopos(records: list[dict]) -> bytes:
    """Сотрудники без должности — список для заполнения."""
    import openpyxl
    from gear.management.commands import mp
    df = pd.DataFrame.from_records(records, columns=[c[0] for c in NOPOS_COLS] + ["last_label"])
    if "last" in df:
        df["last"] = pd.to_datetime(df["last"], errors="coerce")
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    _table(wb, mp, "Без должности", "Сотрудники без должности", "Должность впишите в справочник и выберите "
           "на вкладке «Сопоставление»", NOPOS_COLS, df)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
