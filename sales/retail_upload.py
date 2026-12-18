# sales/retail_upload.py
"""Файл продаж 1С (Армения): сохранить в am_inbox и загрузить в фоне командой am_load."""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

from django.conf import settings


def inbox() -> Path:
    return Path(settings.MEDIA_ROOT) / "am_inbox"


def start(name: str, data: bytes, force: bool = False, who: str = "") -> tuple[bool, str]:
    """(ok, сообщение). Загрузка идёт в фоне 1–3 минуты; итог — в журнале."""
    if not name.lower().endswith(".xlsx"):
        return False, "Нужен файл продаж 1С в формате .xlsx"
    folder = inbox() / "sales"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{hashlib.sha1(data).hexdigest()[:12]}_{Path(name).name}"
    target.write_bytes(data)
    from utils.bsparsers.am.sales import is_sales_file
    if not is_sales_file(target):
        return False, f"«{name}» не похож на файл продаж и возвратов 1С"
    with log_path().open("a", encoding="utf-8") as lf:
        lf.write(f"\n=== {name}{f' ({who})' if who else ''}\n")
        lf.flush()
        cmd = [sys.executable, str(Path(settings.BASE_DIR) / "manage.py"), "am_load", str(target),
               "--lock", str(inbox() / ".load.lock")]
        if force:
            cmd.append("--force")
        subprocess.Popen(cmd, cwd=settings.BASE_DIR, stdout=lf, stderr=subprocess.STDOUT, start_new_session=True)
    return True, f"«{name}» загружается в фоне (1–3 минуты)"


def log_path() -> Path:
    inbox().mkdir(parents=True, exist_ok=True)
    return inbox() / "load.log"


def log_tail(size: int = 20000) -> str:
    p = log_path()
    return p.read_text(encoding="utf-8")[-size:] if p.exists() else "Журнал пуст"


def busy() -> bool:
    """Идёт ли загрузка (файл блокировки занят)."""
    lock = inbox() / ".load.lock"
    if not lock.exists():
        return False
    import fcntl
    with lock.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_UN)
            return False
        except OSError:
            return True


def months():
    from django.db.models import Count, Q, Sum
    from .models import RetailSale
    rows = list(RetailSale.objects.values("owner__name", "period")
                .annotate(sales=Sum("amount_novat", filter=Q(kind="sale")),
                          returns=Sum("amount_novat", filter=Q(kind="return")),
                          cost=Sum("cost_total", filter=Q(kind="sale")),
                          cost_ret=Sum("cost_total", filter=Q(kind="return")),
                          rows=Count("id"))
                .order_by("-period", "owner__name")[:36])
    for m in rows:
        m["net"] = float((m["sales"] or 0) - (m["returns"] or 0))
        m["cost_net"] = float((m["cost"] or 0) - (m["cost_ret"] or 0))
    return rows
