# payroll/admin.py
from pathlib import Path

from django.conf import settings
from django import forms
from django.contrib import admin, messages
from django.db.models import Count, Q, Sum
from django.shortcuts import redirect
from django.urls import path, reverse
from django.utils.html import format_html

from .models import PayrollLine


def _num(v):
    return format_html('<span class="num">{}</span>', f"{v:,.0f}".replace(",", "\u00a0"))


@admin.register(PayrollLine)
class PayrollLineAdmin(admin.ModelAdmin):
    change_list_template = "admin/payroll/payrollline/change_list.html"
    list_display = ("period_m", "name_ru", "position_ru", "department", "accrued_m", "income_tax_m", "net_m",
                    "cp_m")
    list_display_links = ("name_ru",)
    list_filter = ("owner", "period", ("counterparty", admin.EmptyFieldListFilter), "department")
    search_fields = ("name_ru", "name_orig", "position", "position_ru", "tab_no", "counterparty__name")
    readonly_fields = [f.name for f in PayrollLine._meta.fields if f.name not in ("counterparty", "contract")]
    raw_id_fields = ("counterparty", "contract")
    actions = ["rematch_action"]
    list_per_page = 100

    @admin.display(description="Месяц", ordering="period")
    def period_m(self, obj):
        return format_html('<span class="nw">{}</span>', f"{obj.period:%m.%Y}")

    @admin.display(description="Начислено", ordering="accrued")
    def accrued_m(self, obj):
        return _num(obj.accrued)

    @admin.display(description="Подоходный", ordering="income_tax")
    def income_tax_m(self, obj):
        return _num(obj.income_tax)

    @admin.display(description="На руки")
    def net_m(self, obj):
        return _num(obj.net)

    @admin.display(description="Контрагент", ordering="counterparty__name")
    def cp_m(self, obj):
        if obj.counterparty_id:
            return format_html('<span class="badge-ok">✓</span> <span class="muted">{}</span>', obj.counterparty.name)
        return format_html('<span class="badge-warn">не сопоставлен</span>')

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("owner", "counterparty")

    def has_add_permission(self, request):
        return False

    @admin.action(description="Сопоставить заново с контрагентами (после того, как завели контрагента / договор)")
    def rematch_action(self, request, queryset):
        from .loader import rematch
        n = sum(rematch(o) for o in {ln.owner for ln in queryset.select_related("owner")})
        messages.info(request, f"Сопоставлено строк: {n}")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        from .loader import spread
        n = spread(obj)
        if n > 1:
            messages.info(request, f"Привязка применена ко всем месяцам этого сотрудника: {n} строк")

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
                            new=Count("id", filter=Q(counterparty__isnull=True)
                                      & ~Q(name_orig="Без разбивки по сотрудникам")))
                  .order_by("-period", "owner__name")[:36])
        unmatched = (PayrollLine.objects.filter(counterparty__isnull=True)
                     .exclude(name_orig="Без разбивки по сотрудникам")
                     .values("person_key").distinct().count())
        extra = {"pr_months": months, "pr_new": unmatched,
                 "pr_owners": Owners.objects.order_by("name").values("id", "name")}
        return super().changelist_view(request, {**(extra_context or {}), **extra})


from .models import PayrollDashboard, Position  # noqa: E402


class PositionForm(forms.ModelForm):
    class Meta:
        model = Position
        fields = ("name", "aliases")

    def validate_unique(self):
        """Название, которое уже есть, — не ошибка: должности объединяются (см. save_model)."""


@admin.register(Position)
class PositionAdmin(admin.ModelAdmin):
    form = PositionForm
    list_display = ("name", "staff", "aliases_short")
    search_fields = ("name", "aliases")
    ordering = ("name",)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_n=Count("contracts", distinct=True))

    @admin.display(description="Трудовых договоров", ordering="_n")
    def staff(self, obj):
        return obj._n

    @admin.display(description="Как написано в ведомостях")
    def aliases_short(self, obj):
        return ", ".join(obj.alias_list()) or "—"

    def save_model(self, request, obj, form, change):
        """Переименование: прежнее название — в варианты. Название уже есть — объединить с той должностью."""
        from contracts.models import Contracts
        obj.name = " ".join(obj.name.split())
        old = Position.objects.filter(pk=obj.pk).values_list("name", flat=True).first() if change else None
        target = Position.objects.filter(name__iexact=obj.name).exclude(pk=obj.pk).first()
        if target:
            for a in [old or obj.name, *obj.alias_list()]:
                target.add_alias(a)
            target.save()
            if change:
                n = Contracts.objects.filter(position_id=obj.pk).update(position=target)
                Position.objects.filter(pk=obj.pk).delete()
                messages.info(request, f"Должность «{old}» объединена с «{target.name}»; договоров перенесено: {n}.")
            request._pos_merged = target
            return
        if old and old != obj.name:
            obj.add_alias(old)
        super().save_model(request, obj, form, change)

    def response_add(self, request, obj, post_url_continue=None):
        if getattr(request, "_pos_merged", None):
            return redirect(reverse("admin:payroll_position_changelist"))
        return super().response_add(request, obj, post_url_continue)

    def response_change(self, request, obj):
        if getattr(request, "_pos_merged", None):
            return redirect(reverse("admin:payroll_position_changelist"))
        return super().response_change(request, obj)


@admin.register(PayrollDashboard)
class PayrollDashboardAdmin(admin.ModelAdmin):
    change_list_template = "admin/payroll/payrolldashboard/launcher.html"

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return self.model.objects.none()
