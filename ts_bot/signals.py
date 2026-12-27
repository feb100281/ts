# ts_bot/signals.py
"""Сигналы в течение дня: выручка ниже обычного, закончился хит, касса больше лимита."""
from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from . import fin, fmt, store, views
from . import sections as sec
from .fmt import esc
from .tg import Bot, TelegramError

log = logging.getLogger("ts_bot")
TZ = ZoneInfo("Asia/Yerevan")


def settings() -> dict:
    def num(key, default):
        try:
            return float(store.kv_get(key) or default)
        except ValueError:
            return default
    return {"low_pct": num("sig_low_pct", 70), "from_hour": int(num("sig_from_hour", 15)),
            "cash_limit": num("sig_cash_limit", 0), "hits": int(num("sig_hits", 30))}


def recipients() -> list[int]:
    out = {u["tg_id"] for u in store.users() if u["active"] and "alerts" in sec.parse(u["sections"])}
    return sorted(out | store.admins())


def _once(key: str) -> bool:
    """True, если сигнал с этим ключом сегодня ещё не отправляли."""
    k = f"sig:{datetime.now(TZ):%Y-%m-%d}:{key}"
    if store.kv_get(k):
        return False
    store.kv_set(k, "1")
    return True


def check_sales(cfg) -> str | None:
    now = datetime.now(TZ)
    if now.hour < cfg["from_hour"]:
        return None
    c, x, _, _ = views.frames("AMD")
    if x.empty:
        return None
    to = views._data_to(c)
    today = pd.Timestamp(now.date())
    if to is None or to.date() < now.date():
        if now.hour >= cfg["from_hour"] and _once("nodata"):
            return (f"⚠️ За сегодня в хранилище ещё нет чеков (последние данные {to:%d.%m %H:%M}). "
                    "Проверьте, работает ли касса и выгрузка из 1С." if to else None)
        return None
    h = to.hour + to.minute / 60
    cur = x[(x["d"] == today) & (x["ts"] <= to)]["rev"].sum()
    past = []
    for i in range(1, 5):
        d = today - pd.Timedelta(days=7 * i)
        dd = x[x["d"] == d]
        if len(dd):
            past.append(dd[(dd["ts"].dt.hour + dd["ts"].dt.minute / 60) <= h]["rev"].sum())
    if not past or not sum(past):
        return None
    norm = sum(past) / len(past)
    ratio = cur / norm * 100
    if ratio < cfg["low_pct"] and _once("low"):
        return (f"📉 <b>Продажи ниже обычного</b>\nК {to:%H:%M} выручка <b>{fmt.mln(cur)}</b> — это {ratio:.0f}% "
                f"от обычного для {fmt.WD[now.weekday()]} к этому часу ({fmt.mln(norm)}).")
    return None


def check_hits(cfg) -> str | None:
    _, x, st, _ = views.frames("AMD")
    if st.empty:
        return None
    goods = st[~st["pack"]]
    a = goods.groupby("article").agg(name=("name", "first"), brand=("brand", "first"), on_hand=("on_hand", "sum"),
                                     sold_28=("sold_28", "sum"))
    hits = a.sort_values("sold_28", ascending=False).head(cfg["hits"])
    hits = hits[hits["sold_28"] >= 5]
    today = pd.Timestamp(datetime.now(TZ).date())
    sold_today = x[x["d"] == today].groupby("article")["qty"].sum()
    gone = []
    for art, r in hits.iterrows():
        left = r["on_hand"] - sold_today.get(art, 0.0)
        if r["on_hand"] > 0 and left <= 0 and _once(f"hit:{art}"):
            gone.append(f"• {esc(r['name'][:32])}{' · ' + esc(r['brand']) if r['brand'] else ''}, арт. {esc(art)} "
                        f"(за 28 дн. продано {fmt.num(r['sold_28'])})")
    if gone:
        return "🔥 <b>Закончился ходовой товар</b>\n" + "\n".join(gone)
    return None


def check_cash(cfg) -> str | None:
    if not cfg["cash_limit"]:
        return None
    bal = fin.balances()
    cash = [r for r in bal["rows"] if r["cash"]]
    total = sum(r["amd"] or 0 for r in cash)
    if total > cfg["cash_limit"] and _once("cash"):
        on = max((r["date"] for r in cash), default=None)
        return (f"💵 <b>В кассе больше лимита</b>\n{fmt.money(total)} на {fmt.dday(on) if on else '—'} при лимите "
                f"{fmt.money(cfg['cash_limit'])}. Пора сдать наличные в банк.")
    return None


def run(bot: Bot) -> int:
    cfg = settings()
    msgs = []
    for fn in (check_sales, check_hits, check_cash):
        try:
            m = fn(cfg)
        except Exception as exc:  # noqa: BLE001
            log.warning("сигнал %s: %s", fn.__name__, exc)
            m = None
        if m:
            msgs.append((fn.__name__, m))
    sent = 0
    for name, m in msgs:
        for uid in recipients():
            if name == "check_cash" and not (store.is_admin(uid) or store.can(uid, "bank")):
                continue
            try:
                bot.send(uid, m)
                sent += 1
            except TelegramError as exc:
                log.warning("сигнал %s → %s: %s", name, uid, exc)
    return sent
