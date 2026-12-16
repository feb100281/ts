# payroll/models.py
"""Расчётные ведомости по компаниям (начисление зарплаты). Сотрудник — контрагент с трудовым договором."""
from django.db import models


class Position(models.Model):
    """Справочник должностей. Должность сотрудника — в его трудовом договоре (contracts.Contracts.position)."""

    name = models.CharField("Должность", max_length=255, unique=True)
    aliases = models.TextField("Как написано в ведомостях", blank=True, default="",
                               help_text="По строке на вариант. Прежнее название при переименовании "
                                         "добавляется сюда само — такие должности в ведомостях показываются "
                                         "под этим названием")

    class Meta:
        verbose_name = "Должность"
        verbose_name_plural = "Должности"
        ordering = ["name"]

    def __str__(self):
        return self.name

    @staticmethod
    def norm(text) -> str:
        return " ".join(str(text or "").split()).lower()

    def alias_list(self) -> list[str]:
        return [a.strip() for a in (self.aliases or "").splitlines() if a.strip()]

    def add_alias(self, text) -> None:
        text = " ".join(str(text or "").split())
        if text and self.norm(text) != self.norm(self.name) and \
                self.norm(text) not in {self.norm(a) for a in self.alias_list()}:
            self.aliases = "\n".join(self.alias_list() + [text])

    @classmethod
    def lookup(cls) -> dict:
        """Название или вариант из ведомости (в нижнем регистре) → название в справочнике."""
        out = {}
        for p in cls.objects.all():
            for a in p.alias_list():
                out[cls.norm(a)] = p.name
        for p in cls.objects.all():
            out[cls.norm(p.name)] = p.name
        return out


class PayrollLine(models.Model):
    """Строка расчётной ведомости: сотрудник × месяц. Суммы — в валюте компании."""

    owner = models.ForeignKey("corporate.Owners", on_delete=models.CASCADE, verbose_name="Компания")
    period = models.DateField("Месяц", db_index=True)
    counterparty = models.ForeignKey("counterparties.Counterparty", on_delete=models.SET_NULL, null=True,
                                     blank=True, related_name="payroll_lines", verbose_name="Сотрудник (контрагент)")
    contract = models.ForeignKey("contracts.Contracts", on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="payroll_lines", verbose_name="Трудовой договор")
    person_key = models.CharField("Ключ сотрудника", max_length=64, blank=True, default="", db_index=True,
                                  help_text="Отпечаток номера соцкарты / СНИЛС; сам номер не хранится")
    tab_no = models.CharField("Табельный номер", max_length=50, blank=True, default="")
    name_orig = models.CharField("ФИО в ведомости", max_length=255)
    name_ru = models.CharField("ФИО", max_length=255, blank=True, default="")
    department = models.CharField("Подразделение", max_length=100, blank=True, default="")
    position = models.CharField("Должность", max_length=255, blank=True, default="")
    position_ru = models.CharField("Должность по-русски", max_length=255, blank=True, default="")
    contract_type = models.CharField("Тип договора", max_length=50, blank=True, default="")

    accrued = models.DecimalField("Начислено всего", max_digits=16, decimal_places=2, default=0)
    base = models.DecimalField("Оклад (штат)", max_digits=16, decimal_places=2, default=0)
    hourly = models.DecimalField("Почасовая оплата и надбавки", max_digits=16, decimal_places=2, default=0)
    other = models.DecimalField("Прочие доплаты", max_digits=16, decimal_places=2, default=0)
    vacation = models.DecimalField("Отпускные", max_digits=16, decimal_places=2, default=0)
    sick = models.DecimalField("Больничные", max_digits=16, decimal_places=2, default=0)
    final = models.DecimalField("Окончательный расчёт", max_digits=16, decimal_places=2, default=0)

    income_tax = models.DecimalField("Подоходный налог / НДФЛ", max_digits=16, decimal_places=2, default=0)
    pension = models.DecimalField("Пенсионный взнос", max_digits=16, decimal_places=2, default=0)
    stamp = models.DecimalField("Гербовый взнос", max_digits=16, decimal_places=2, default=0)
    insurance = models.DecimalField("Страховой взнос (удержан)", max_digits=16, decimal_places=2, default=0)
    withheld_other = models.DecimalField("Прочие удержания", max_digits=16, decimal_places=2, default=0)
    paid = models.DecimalField("Выплачено в месяце", max_digits=16, decimal_places=2, default=0)
    to_pay = models.DecimalField("К выплате", max_digits=16, decimal_places=2, default=0)
    employer = models.DecimalField("Взносы работодателя", max_digits=16, decimal_places=2, default=0)
    employer_ns = models.DecimalField("в т.ч. взносы от несчастных случаев", max_digits=16, decimal_places=2,
                                      default=0)

    items = models.JSONField("Все графы ведомости", default=dict, blank=True)
    source_file = models.CharField("Файл", max_length=255, blank=True, default="")
    source_sha1 = models.CharField("Отпечаток файла", max_length=40, blank=True, default="", db_index=True)
    loaded_at = models.DateTimeField("Загружено", auto_now_add=True)

    class Meta:
        verbose_name = "Строка ведомости"
        verbose_name_plural = "Строки ведомостей"
        ordering = ["-period", "owner", "department", "name_ru"]
        indexes = [models.Index(fields=["owner", "period"], name="payroll_owner_period")]

    def __str__(self):
        return f"{self.name_ru or self.name_orig} · {self.period:%m.%Y}"

    @property
    def net(self):
        """Зарплата сотруднику после налогов и взносов."""
        return self.accrued - self.income_tax - self.pension - self.stamp - self.insurance


class PayrollDashboard(models.Model):
    """Пункт меню и право доступа к дашборду «Зарплата»; таблицы нет."""

    class Meta:
        managed = False
        verbose_name = "Дашборд и загрузка"
        verbose_name_plural = "Дашборд и загрузка"
