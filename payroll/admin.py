# payroll/admin.py
from pathlib import Path

from django.conf import settings
from django.contrib import admin, messages
from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils.html import format_html

from .models import Employee, PayrollLine


def _norm(s: str) -> list[str]:
    return (s or "").upper().replace("Ё", "Е").replace(".", " ").split()


def find_counterparty(name: str):
    """Контрагент с тем же ФИО: совпадение фамилии и имени (отчество может отсутствовать)."""
    from counterparties.models import Counterparty
    w = _norm(name)
    if len(w) < 2:
        return None
    qs = Counterparty.objects.filter(name__icontains=w[0]).only("id", "name")[:50]
    hits = []
    for cp in qs:
        c = _norm(cp.name)
        if len(c) >= 2 and ({c[0], c[1]} == {w[0], w[1]}):        # порядок «Имя Фамилия» тоже
            if len(w) > 2 and len(c) > 2 and w[2] != c[2]:
                continue
            hits.append(cp)
    return hits[0] if len(hits) == 1 else None


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "tab_no", "counterparty", "is_active", "lines_count")
    list_filter = ("owner", "is_active")
    search_fields = ("name", "name_orig", "tab_no")
    raw_id_fields = ("counterparty",)
    readonly_fields = ("person_key", "created_at")

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_n=Count("lines"))

    @admin.display(description="Месяцев в ведомостях", ordering="_n")
    def lines_count(self, obj):
        return obj._n

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        from .loader import relink
        n = relink(obj)
        if n:
            messages.info(request, f"Привязано строк ведомостей: {n}")


@admin.register(PayrollLine)
class PayrollLineAdmin(admin.ModelAdmin):
    change_list_template = "admin/payroll/payrollline/change_list.html"
    list_display = ("period_m", "owner", "department", "name_ru", "position_ru", "accrued", "income_tax",
                    "net_m", "to_pay", "in_directory")
    list_filter = ("owner", "period", ("employee", admin.EmptyFieldListFilter), "department")
    search_fields = ("name_ru", "name_orig", "position", "position_ru", "tab_no")
    readonly_fields = [f.name for f in PayrollLine._meta.fields if f.name != "employee"]
    raw_id_fields = ("employee",)
    actions = ["create_employees"]
    list_per_page = 100

    @admin.display(description="Месяц", ordering="period")
    def period_m(self, obj):
        return f"{obj.period:%m.%Y}"

    @admin.display(description="На руки (до выплат)")
    def net_m(self, obj):
        return f"{obj.net:,.0f}".replace(",", " ")

    @admin.display(description="Справочник")
    def in_directory(self, obj):
        if obj.employee_id:
            return format_html('<span style="color:#2f6656">✓</span>')
        return format_html('<b style="color:#b45309">новый</b>')

    def has_add_permission(self, request):
        return False

    # ------------------------------------------------------------ сотрудники
    @admin.action(description="Создать сотрудников из выбранных строк (новых)")
    def create_employees(self, request, queryset):
        rows, seen = [], set()
        for ln in queryset.filter(employee__isnull=True).order_by("owner", "name_ru", "-period"):
            if (ln.owner_id, ln.person_key) in seen:
                continue
            seen.add((ln.owner_id, ln.person_key))
            ln.cp_match = find_counterparty(ln.name_ru)
            rows.append(ln)
        if not rows:
            messages.info(request, "Среди выбранных строк новых сотрудников нет.")
            return None
        if request.POST.get("confirm") != "yes":
            return render(request, "admin/payroll/payrollline/confirm_employees.html", {
                **self.admin_site.each_context(request), "rows": rows, "action": "create_employees",
                "selected": request.POST.getlist(admin.helpers.ACTION_CHECKBOX_NAME),
                "action_checkbox_name": admin.helpers.ACTION_CHECKBOX_NAME,
                "title": "Создать сотрудников"})
        from .loader import relink
        made = 0
        for ln in rows:
            if Employee.objects.filter(owner=ln.owner, person_key=ln.person_key).exists():
                continue
            cp = ln.cp_match
            e = Employee.objects.create(owner=ln.owner, name=(cp.name if cp else ln.name_ru or ln.name_orig)[:255],
                                        name_orig=ln.name_orig, tab_no=ln.tab_no, person_key=ln.person_key,
                                        counterparty=cp)
            relink(e)
            made += 1
        messages.success(request, f"Создано сотрудников: {made}")
        return None

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        e = obj.employee
        if e and not e.person_key:                       # ручная привязка: запоминаем ключ за сотрудником
            e.person_key = obj.person_key
            e.save(update_fields=["person_key"])
        if e:
            from .loader import relink
            relink(e)

    # ------------------------------------------------------------ загрузка
    def get_urls(self):
        return [path("upload/", self.admin_site.admin_view(self.upload_view), name="payroll_payrollline_upload"),
                *super().get_urls()]

    def upload_view(self, request):
        back = redirect(reverse("admin:payroll_payrollline_changelist"))
        if request.method != "POST":
            return back
        from corporate.models import Owners
        from .loader import load_file
        owner = Owners.objects.filter(pk=request.POST.get("owner")).first()
        files = request.FILES.getlist("files")
        if not owner or not files:
            messages.error(request, "Выберите компанию и файл(ы) ведомости.")
            return back
        folder = Path(settings.MEDIA_ROOT) / "payroll_inbox" / str(owner.pk)
        folder.mkdir(parents=True, exist_ok=True)
        for f in files:
            target = folder / Path(f.name).name
            with open(target, "wb") as out:
                for chunk in f.chunks():
                    out.write(chunk)
            log = []
            try:
                res = load_file(target, owner, log=log.append)
                level = messages.WARNING if res["new"] or res["warnings"] else messages.SUCCESS
                messages.add_message(request, level, f"{f.name}: " + " | ".join(log))
            except Exception as e:
                messages.error(request, f"{f.name}: {type(e).__name__}: {e}")
        return back

    def changelist_view(self, request, extra_context=None):
        from corporate.models import Owners
        months = (PayrollLine.objects.values("owner__name", "period")
                  .annotate(rows=Count("id"), accrued=Sum("accrued"), tax=Sum("income_tax"),
                            new=Count("id", filter=Q(employee__isnull=True)))
                  .order_by("-period", "owner__name")[:36])
        extra = {"pr_months": months,
                 "pr_owners": Owners.objects.order_by("name").values("id", "name"),
                 "pr_new": PayrollLine.objects.filter(employee__isnull=True).values("person_key").distinct().count()}
        return super().changelist_view(request, {**(extra_context or {}), **extra})
