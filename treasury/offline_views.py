# treasury/offline_views.py
"""Страница «Офлайн-разноска»: скачать Excel по компании и загрузить заполненный."""
from __future__ import annotations

from django.contrib import messages
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render
from django.utils.http import content_disposition_header


def offline_view(request):
    from corporate.models import Owners
    from . import offline

    if not request.user.has_perm("treasury.change_cfdata"):
        return HttpResponseForbidden("Нет права менять CF документы.")
    owners = Owners.objects.order_by("name")
    report, owner_id = None, request.GET.get("owner") or request.POST.get("owner")

    if request.method == "GET" and request.GET.get("download") and owner_id:
        p = offline.gather(int(owner_id))
        data = offline.build(p)
        name = f"Разноска {p['owner']} {p['made']:%d.%m.%Y}.xlsx"
        resp = HttpResponse(data, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp["Content-Disposition"] = content_disposition_header(True, name)
        return resp

    if request.method == "POST" and request.FILES.get("file"):
        try:
            parsed = offline.parse(request.FILES["file"].read())
            owner_id = owner_id or parsed["owner_id"]
            report = offline.apply(parsed, int(owner_id))
            messages.success(request, f"Загружено: операций {report['ops']}, строк сплитов {report['splits']}, "
                                      f"новых договоров {report['contracts']}, условий {report['conds']}, "
                                      f"новых контрагентов {report['cps']}.")
        except Exception as e:
            messages.error(request, f"Файл не загружен, ничего не изменено: {e}")

    return render(request, "admin/treasury/cfdata/offline.html", {
        "title": "Офлайн-разноска", "owners": owners, "owner_id": str(owner_id or ""), "report": report,
        "opts": None,
    })
