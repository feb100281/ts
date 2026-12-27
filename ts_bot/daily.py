# ts_bot/daily.py
"""Утренняя рассылка: картинка, сводка с выводами, Excel."""
from __future__ import annotations

import logging
from datetime import datetime

from . import sections as sec
from . import store, views
from .tg import Bot, TelegramError

log = logging.getLogger("ts_bot")


def _split(text: str) -> list[str]:
    from .app import split
    return split(text)


def broadcast(bot: Bot, recipients: list[int], mark: bool = True, preview: bool = False) -> dict:
    """Каждый день — сводка за вчера; по понедельникам ещё итоги недели, 1-го числа — итоги месяца."""
    today = views.today_am()
    extra = []
    if today.weekday() == 0:
        extra.append(("week", views.weekly("AMD")))
    if today.day == 1:
        extra.append(("month", views.monthly("AMD")))
    full = views.morning("AMD", with_finance=True)
    short = None
    files = {}
    ok, failed = 0, []
    for uid in recipients:
        fin_ok = store.is_admin(uid) or bool(store.sections_of(uid) & sec.FINANCE)
        r = full
        if not fin_ok:
            short = short or views.morning("AMD", with_finance=False)
            r = short
        try:
            if preview:
                bot.send(uid, "👀 <b>Так выглядит утренняя рассылка</b> (отправлено только вам)")
            for _, e in extra:
                if e.pngs:
                    bot.album(uid, e.pngs)
                for part in _split(e.text):
                    bot.send(uid, part, silent=True)
            if r.pngs:
                bot.album(uid, r.pngs, silent=bool(extra))
            for part in _split(r.text):
                bot.send(uid, part, silent=True)
            if r.xlsx:
                if id(r) not in files:
                    files[id(r)] = r.xlsx()
                bot.document(uid, *files[id(r)], silent=True)
            ok += 1
        except TelegramError as exc:
            u = store.user(uid) or {}
            failed.append(u.get("name") or str(uid))
            log.warning("рассылка %s: %s", uid, exc)
    if mark:
        store.kv_set("mail_sent", datetime.now().strftime("%d.%m.%Y %H:%M"))
        store.kv_set("mail_day", datetime.now().strftime("%Y-%m-%d"))
    return {"ok": ok, "all": len(recipients), "failed": failed}
