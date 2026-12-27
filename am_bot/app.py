# am_bot/app.py
"""Обработка сообщений и кнопок бота Армении."""
from __future__ import annotations

import logging
import traceback
from datetime import date, timedelta

from . import periods, store, views
from . import sections as sec
from .fmt import esc
from .tg import Bot, Busy, TelegramError

log = logging.getLogger("am_bot")

PERIOD_SECTIONS = {"sales", "sellers", "pay", "moves"}
TITLE_PERIOD = dict(periods.BUTTONS)
DIM_BTN = [("brand", "Бренды"), ("tg", "TG"), ("collection", "Коллекции"), ("division", "Division"),
           ("gender", "Gender"), ("category", "Main/Acc")]
LIMIT = 4000


def split(text: str, n: int = LIMIT) -> list[str]:
    parts, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > n and cur:
            parts.append(cur)
            cur = ""
        cur += (("\n" if cur else "") + line)
    if cur:
        parts.append(cur)
    return parts or [""]


def kb(rows) -> dict:
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in r] for r in rows if r]}


class App:
    def __init__(self, bot: Bot):
        self.bot = bot
        self.wait: dict[int, tuple] = {}          # чего ждём от пользователя текстом
        self.drafts: dict[int, set] = {}           # разделы черновика приглашения / прав

    # ── служебное ──────────────────────────────────────────────────────────
    def cur(self, uid: int) -> str:
        return store.kv_get(f"cur:{uid}") or "AMD"

    def menu(self, uid: int) -> dict:
        return {"keyboard": [[{"text": t} for t in r] for r in sec.menu_rows(store.sections_of(uid),
                                                                               store.is_admin(uid))],
                "resize_keyboard": True, "is_persistent": True}

    def say(self, chat, text, markup=None):
        parts = split(text)
        for i, p in enumerate(parts):
            self.bot.send(chat, p, markup if i == len(parts) - 1 else None)

    # ── входные точки ──────────────────────────────────────────────────────
    def handle(self, upd: dict) -> None:
        try:
            if "callback_query" in upd:
                self.on_callback(upd["callback_query"])
            elif "message" in upd:
                self.on_message(upd["message"])
        except Exception as exc:  # noqa: BLE001
            log.error("ошибка обработки: %s\n%s", exc, traceback.format_exc())
            chat = (upd.get("message") or (upd.get("callback_query") or {}).get("message") or {}).get("chat", {}).get("id")
            if chat:
                try:
                    self.bot.send(chat, "⚠️ Не получилось подготовить ответ. Попробуйте ещё раз чуть позже.")
                except TelegramError:
                    pass

    def on_message(self, m: dict) -> None:
        frm, chat = m.get("from") or {}, m["chat"]["id"]
        if m["chat"].get("type") != "private" or not frm:
            return
        uid = frm["id"]
        text = (m.get("text") or "").strip()
        if text.startswith("/start"):
            return self.start(frm, chat, text[6:].strip())
        if not store.allowed(uid):
            return self.no_access(frm, chat)
        store.touch(frm)
        if text in ("/menu", "Меню"):
            return self.bot.send(chat, "Главное меню 👇", self.menu(uid))
        if text == "/help":
            return self.help(uid, chat)
        if text == sec.ADMIN_BUTTON and store.is_admin(uid):
            return self.admin_menu(chat)
        key = sec.BUTTON_KEY.get(text)
        if key:
            self.wait.pop(uid, None)
            return self.open_section(uid, chat, key)
        w = self.wait.pop(uid, None)
        if w:
            return self.on_wait(uid, chat, w, text)
        self.bot.send(chat, "Выберите раздел в меню внизу 👇", self.menu(uid))

    def start(self, frm, chat, code: str) -> None:
        uid = frm["id"]
        if code:
            inv = store.use_invite(code, frm)
            if inv:
                store.log(uid, f"вошёл по приглашению «{inv['note']}»")
                self.bot.send(chat, f"👋 Добро пожаловать! Вам открыт доступ: {esc(sec.label(sec.parse(inv['sections'])))}.\n\n"
                                    "Разделы — в меню внизу.", self.menu(uid))
                for a in store.admins():
                    try:
                        self.bot.send(a, f"✅ {esc(frm.get('first_name', ''))} вошёл(ла) в бота по приглашению «{esc(inv['note'])}».")
                    except TelegramError:
                        pass
                return
            if not store.allowed(uid):
                return self.bot.send(chat, "Приглашение уже использовано или устарело. Попросите новое у администратора.")
        if not store.allowed(uid):
            return self.no_access(frm, chat)
        store.touch(frm)
        self.bot.send(chat, "🇦🇲 <b>Армения · продажи и финансы</b>\n\n"
                            "Каждое утро в 7:30 МСК — сводка за вчера. Остальное — в меню внизу 👇", self.menu(uid))

    def no_access(self, frm, chat) -> None:
        uid = frm["id"]
        self.bot.send(chat, "🔒 Это закрытый бот. Доступ выдаёт администратор.\n"
                            f"Ваш Telegram ID: <code>{uid}</code> — заявка отправлена администратору.")
        flag = f"req:{uid}:{date.today()}"
        if store.kv_get(flag):
            return
        store.kv_set(flag, "1")
        store.kv_set(f"reqfrom:{uid}", "|".join(str(frm.get(k) or "") for k in ("first_name", "last_name", "username")))
        name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x)
        un = f" @{frm['username']}" if frm.get("username") else ""
        for a in store.admins():
            try:
                self.bot.send(a, f"🙋 Просит доступ: <b>{esc(name)}</b>{esc(un)} (ID <code>{uid}</code>)",
                              kb([[("Продажи", f"rq:{uid}:sales"), ("Всё", f"rq:{uid}:all")],
                                  [("Отклонить", f"rq:{uid}:no")]]))
            except TelegramError:
                pass

    def help(self, uid, chat) -> None:
        keys = store.sections_of(uid)
        lines = ["<b>Что умеет бот</b>", ""]
        lines += [f"{sec.BUTTON.get(k, '📨')} {sec.TITLE[k]} — {sec.ABOUT[k]}" for k in sec.KEYS if k in keys]
        lines += ["", "Свой период можно ввести текстом: <code>01.12–15.12</code>, <code>05.12</code>, "
                      "<code>ноябрь</code>, <code>11.2026</code>."]
        self.bot.send(chat, "\n".join(lines), self.menu(uid))

    # ── разделы ────────────────────────────────────────────────────────────
    def open_section(self, uid, chat, key) -> None:
        if not store.can(uid, key):
            return self.bot.send(chat, "Этот раздел вам не открыт.")
        if key == "summary":
            return self.show(uid, chat, "v:summary:-")
        if key == "stock":
            return self.show(uid, chat, "v:stock:-")
        if key == "loans":
            return self.show(uid, chat, "v:loans:0")
        if key == "manpack":
            return self.show(uid, chat, "v:manpack:-")
        if key == "bank":
            return self.show(uid, chat, "v:bank:last")
        if key == "assort":
            return self.show(uid, chat, "a:brand:m")
        default = "d" if key in ("sales", "pay") else "m"
        self.show(uid, chat, f"v:{key}:{default}")

    def render(self, uid, payload: str) -> tuple[views.Reply, dict | None, str]:
        """payload: v:<раздел>:<аргумент> или a:<разрез>:<период>. Возвращает ответ, кнопки, ключ раздела."""
        cur = self.cur(uid)
        kind, a, b = payload.split(":", 2)
        if kind == "a":
            key = "assort"
            if not store.can(uid, key):
                raise PermissionError
            r = views.assort(a, b, cur)
            rows = [[(("• " if d == a else "") + t, f"a:{d}:{b}") for d, t in DIM_BTN[:3]],
                    [(("• " if d == a else "") + t, f"a:{d}:{b}") for d, t in DIM_BTN[3:]]]
            rows += self.period_rows(f"a:{a}", b)
            rows.append(self.tools(payload, r, f"a:{a}", cur=True))
            return r, kb(rows), key
        key = a
        if not store.can(uid, key):
            raise PermissionError
        if key == "summary":
            r = views.morning(cur, with_finance=bool(store.sections_of(uid) & sec.FINANCE))
            return r, kb([self.tools(payload, r, None, cur=True)]), key
        if key == "stock":
            r = views.stock(cur)
            return r, kb([self.tools(payload, r, None, cur=True)]), key
        if key == "loans":
            r = views.loans(show_closed=b == "1")
            return r, kb([[("Показать погашенные" if b == "0" else "Только действующие", f"v:loans:{'1' if b == '0' else '0'}")],
                          self.tools(payload, r, None)]), key
        if key == "manpack":
            r = views.manpack()
            return r, kb([self.tools(payload, r, None)]), key
        if key == "bank":
            on = None if b == "last" else date(int(b[:4]), int(b[4:6]), int(b[6:]))
            r = views.bank(on)
            today = date.today()
            pm_end = today.replace(day=1) - timedelta(days=1)
            ppm_end = pm_end.replace(day=1) - timedelta(days=1)
            rows = [[("Последние", "v:bank:last"), (f"На {pm_end:%d.%m}", f"v:bank:{pm_end:%Y%m%d}"),
                     (f"На {ppm_end:%d.%m}", f"v:bank:{ppm_end:%Y%m%d}")],
                    [("📅 Другая дата", "w:bank"), ("📥 Excel", "x:" + payload)]]
            return r, kb(rows), key
        fn = {"sales": views.sales, "sellers": views.sellers, "pay": views.payments}.get(key)
        if fn:
            r = fn(b, cur)
        elif key == "moves":
            r = views.moves(b)
        else:
            raise KeyError(key)
        rows = self.period_rows(f"v:{key}", b)
        rows.append(self.tools(payload, r, f"v:{key}", cur=key != "moves"))
        return r, kb(rows), key

    def period_rows(self, prefix: str, active: str) -> list:
        btn = [(("• " if c == active else "") + t, f"{prefix}:{c}") for c, t in periods.BUTTONS]
        return [btn[:3], btn[3:]]

    def tools(self, payload, r, prefix, cur: bool = False) -> list:
        row = []
        if prefix:
            row.append(("📅 Свои даты", f"w:{prefix}"))
        if r.xlsx:
            row.append(("📥 Excel", "x:" + payload))
        if cur:
            row.append(("₽ / ֏", "cur:" + payload))
        return row

    def show(self, uid, chat, payload: str) -> None:
        with Busy(self.bot, chat):
            try:
                r, markup, key = self.render(uid, payload)
            except PermissionError:
                return self.bot.send(chat, "Этот раздел вам не открыт.")
        store.log(uid, _describe(payload))
        if r.png:
            try:
                self.bot.photo(chat, "chart.png", r.png)
            except TelegramError as exc:
                log.warning("картинка: %s", exc)
        self.say(chat, r.text, markup)

    def send_excel(self, uid, chat, payload: str) -> None:
        with Busy(self.bot, chat, "upload_document"):
            try:
                r, _, _ = self.render(uid, payload)
            except PermissionError:
                return self.bot.send(chat, "Этот раздел вам не открыт.")
            if not r.xlsx:
                return self.bot.send(chat, "Для этого раздела файла нет.")
            name, data = r.xlsx()
        store.log(uid, "Excel · " + _describe(payload))
        self.bot.document(chat, name, data)

    # ── кнопки ─────────────────────────────────────────────────────────────
    def on_callback(self, q: dict) -> None:
        frm = q["from"]
        uid = frm["id"]
        chat = q["message"]["chat"]["id"]
        data = q.get("data") or ""
        if not store.allowed(uid):
            self.bot.answer(q["id"], "Нет доступа")
            return
        store.touch(frm)
        self.bot.answer(q["id"])
        head, _, rest = data.partition(":")
        if head in ("v", "a"):
            return self.show(uid, chat, data)
        if head == "x":
            return self.send_excel(uid, chat, rest)
        if head == "cur":
            new = "RUB" if self.cur(uid) == "AMD" else "AMD"
            store.kv_set(f"cur:{uid}", new)
            self.bot.send(chat, f"Суммы теперь в {'рублях ₽ (по курсу на дату чека)' if new == 'RUB' else 'драмах ֏'}.")
            return self.show(uid, chat, rest)
        if head == "w":
            if rest == "bank":
                self.wait[uid] = ("bank",)
                return self.bot.send(chat, "Напишите дату, например <code>30.11.2026</code>.")
            self.wait[uid] = ("period", rest)
            return self.bot.send(chat, "Напишите период: <code>01.12–15.12</code>, один день <code>05.12</code>, "
                                       "месяц <code>ноябрь</code> или <code>11.2026</code>.")
        if head in ("ad", "rq") and store.is_admin(uid):
            return self.on_admin(uid, chat, q, head, rest)

    def on_wait(self, uid, chat, w, text) -> None:
        if w[0] == "period":
            rng = periods.parse(text, date.today())
            if not rng:
                self.wait[uid] = w
                return self.bot.send(chat, "Не понял период. Пример: <code>01.12–15.12</code> или <code>ноябрь</code>.")
            return self.show(uid, chat, f"{w[1]}:{periods.custom_code(*rng)}")
        if w[0] == "bank":
            rng = periods.parse(text, date.today())
            if not rng:
                self.wait[uid] = w
                return self.bot.send(chat, "Не понял дату. Пример: <code>30.11.2026</code>.")
            return self.show(uid, chat, f"v:bank:{rng[1]:%Y%m%d}")
        if w[0] == "invnote" and store.is_admin(uid):
            keys = w[1]
            code = store.create_invite(text[:80], keys, uid)
            store.log(uid, f"создала приглашение «{text[:40]}»")
            link = f"https://t.me/{self.bot.username}?start={code}"
            return self.bot.send(chat, f"🔗 Приглашение для <b>{esc(text[:80])}</b>\n"
                                       f"Доступ: {esc(sec.label(keys))}\n\n{link}\n\n"
                                       "Ссылка одноразовая и действует 24 часа. Перешлите её человеку.",
                                 kb([[("⚙️ Администрирование", "ad:menu")]]))

    # ── администрирование ──────────────────────────────────────────────────
    def admin_menu(self, chat, mid=None) -> None:
        users = store.users()
        active = sum(1 for u in users if u["active"])
        text = (f"⚙️ <b>Администрирование</b>\n\nПользователей: {active} активных из {len(users)}\n"
                f"Утренняя рассылка: 7:30 МСК, получателей {len(store.mail_recipients())}")
        last = store.kv_get("mail_sent")
        if last:
            text += f"\nПоследняя рассылка: {last}"
        markup = kb([[("➕ Пригласить", "ad:inv"), ("👥 Пользователи", "ad:users")],
                     [("👀 Посмотреть рассылку", "ad:prev"), ("📤 Разослать сейчас", "ad:send")],
                     [("🔗 Приглашения", "ad:invs"), ("🕘 Активность", "ad:act")]])
        if mid:
            self.bot.edit(chat, mid, text, markup)
        else:
            self.bot.send(chat, text, markup)

    def _checks(self, keys: set, prefix: str, done: str, back: str) -> dict:
        rows = []
        for k in sec.KEYS:
            rows.append([(("✅ " if k in keys else "▫️ ") + sec.TITLE[k], f"{prefix}{k}")])
        rows.append([("Только продажи", f"{prefix}=sales"), ("Всё", f"{prefix}=all")])
        rows.append([("Готово", done), ("← Назад", back)])
        return kb(rows)

    def on_admin(self, uid, chat, q, head, rest) -> None:
        mid = q["message"]["message_id"]
        if head == "rq":
            tid, _, preset = rest.partition(":")
            tid = int(tid)
            if preset == "no":
                self.bot.edit(chat, mid, "Заявка отклонена.")
                return
            parts = (store.kv_get(f"reqfrom:{tid}") or "||").split("|")
            store.grant({"id": tid, "first_name": parts[0], "last_name": parts[1] or None,
                         "username": parts[2] or None}, sec.PRESETS[preset], note="по заявке")
            store.log(uid, f"выдала доступ ({sec.PRESET_TITLE[preset]}) пользователю {tid}")
            self.bot.edit(chat, mid, f"✅ Доступ выдан: {sec.PRESET_TITLE[preset]}. Права можно поменять в «Пользователи».")
            try:
                self.bot.send(tid, "✅ Вам открыт доступ. Разделы — в меню внизу 👇", self.menu(tid))
            except TelegramError:
                pass
            return
        cmd, _, arg = rest.partition(":")
        if cmd == "menu":
            return self.admin_menu(chat, mid)
        if cmd == "inv":
            self.drafts[uid] = set(sec.PRESETS["sales"])
            return self.bot.edit(chat, mid, "➕ <b>Новое приглашение</b>\nОтметьте разделы, которые откроются:",
                                 self._checks(self.drafts[uid], "ad:it:", "ad:iok", "ad:menu"))
        if cmd == "it":
            d = self.drafts.setdefault(uid, set())
            if arg.startswith("="):
                self.drafts[uid] = d = set(sec.PRESETS[arg[1:]])
            else:
                d ^= {arg}
            return self.bot.edit(chat, mid, "➕ <b>Новое приглашение</b>\nОтметьте разделы, которые откроются:",
                                 self._checks(d, "ad:it:", "ad:iok", "ad:menu"))
        if cmd == "iok":
            keys = self.drafts.pop(uid, set()) or set(sec.PRESETS["sales"])
            self.wait[uid] = ("invnote", sorted(keys, key=sec.KEYS.index))
            return self.bot.edit(chat, mid, f"Доступ: {esc(sec.label(keys))}\n\n"
                                            "Напишите, для кого приглашение — имя или должность (видно только вам).")
        if cmd == "invs":
            inv = store.pending_invites()
            if not inv:
                return self.bot.edit(chat, mid, "Неиспользованных приглашений нет.", kb([[("← Назад", "ad:menu")]]))
            rows = [[(f"✖️ {i['note'][:28]} · до {i['expires'][11:16]}", f"ad:ic:{i['code']}")] for i in inv]
            rows.append([("← Назад", "ad:menu")])
            return self.bot.edit(chat, mid, "🔗 <b>Действующие приглашения</b>\nНажмите, чтобы отменить:", kb(rows))
        if cmd == "ic":
            store.cancel_invite(arg)
            store.log(uid, "отменила приглашение")
            return self.on_admin(uid, chat, q, "ad", "invs")
        if cmd == "users":
            us = store.users()
            rows = [[(("🟢 " if u["active"] else "⚪️ ") + (u["name"] or str(u["tg_id"]))[:30]
                      + (" 👑" if store.is_admin(u["tg_id"]) else ""), f"ad:u:{u['tg_id']}")] for u in us]
            rows.append([("← Назад", "ad:menu")])
            return self.bot.edit(chat, mid, "👥 <b>Пользователи</b>", kb(rows))
        if cmd in ("u", "ut", "ua"):
            tid_s, _, key = arg.partition(":")
            tid = int(tid_s)
            u = store.user(tid)
            if not u:
                return self.bot.edit(chat, mid, "Пользователь не найден.", kb([[("← Назад", "ad:users")]]))
            if store.is_admin(tid):
                return self.bot.edit(chat, mid, f"👑 <b>{esc(u['name'])}</b> — администратор, доступ ко всему.",
                                     kb([[("← Назад", "ad:users")]]))
            keys = set(sec.parse(u["sections"]))
            if cmd == "ut":
                keys = set(sec.PRESETS[key[1:]]) if key.startswith("=") else keys ^ {key}
                store.set_sections(tid, keys)
                store.log(uid, f"поменяла права {u['name']}: {sec.label(keys)}")
            if cmd == "ua":
                store.set_active(tid, not u["active"])
                store.log(uid, f"{'отключила' if u['active'] else 'включила'} {u['name']}")
                u = store.user(tid)
            seen = (u["last_seen"] or "")[:16]
            text = (f"{'🟢' if u['active'] else '⚪️'} <b>{esc(u['name'])}</b>"
                    + (f" @{esc(u['username'])}" if u["username"] else "")
                    + f"\nID <code>{tid}</code> · {esc(u['note'] or '')}\nДобавлен {u['added'][:10]}, был(а) {seen}\n"
                    f"Доступ: {esc(sec.label(keys))}")
            markup = self._checks(keys, f"ad:ut:{tid}:", "ad:users", "ad:users")
            markup["inline_keyboard"].insert(-1, [{"text": "⛔ Отключить" if u["active"] else "✅ Включить",
                                                   "callback_data": f"ad:ua:{tid}"}])
            return self.bot.edit(chat, mid, text, markup)
        if cmd == "act":
            rows = store.activity(40)
            lines = ["🕘 <b>Последние действия</b>", ""]
            for r in rows:
                lines.append(f"{r['ts'][5:16].replace('-', '.')} · {esc((r['name'] or str(r['tg_id']))[:18])} · {esc(r['action'])}")
            return self.say(chat, "\n".join(lines) if rows else "Действий пока нет.")
        if cmd == "prev":
            from .daily import broadcast
            store.log(uid, "посмотрела рассылку")
            return broadcast(self.bot, [uid], mark=False, preview=True)
        if cmd == "send":
            n = len(store.mail_recipients())
            return self.bot.edit(chat, mid, f"Разослать сводку сейчас {n} получателям?",
                                 kb([[("Да, разослать", "ad:sendok"), ("Отмена", "ad:menu")]]))
        if cmd == "sendok":
            from .daily import broadcast
            self.bot.edit(chat, mid, "📤 Рассылаю…")
            res = broadcast(self.bot, store.mail_recipients(), mark=True)
            store.log(uid, f"разослала сводку вручную ({res['ok']} из {res['all']})")
            return self.bot.send(chat, f"Готово: доставлено {res['ok']} из {res['all']}."
                                 + (f"\nНе доставлено: {', '.join(res['failed'])}" if res["failed"] else ""))


def _describe(payload: str) -> str:
    kind, a, b = (payload.split(":", 2) + ["", ""])[:3]
    if kind == "a":
        title = f"Бренды и категории · {dict(DIM_BTN).get(a, a)}"
        code = b
    else:
        title, code = sec.TITLE.get(a, a), b
    if code in TITLE_PERIOD:
        title += f" · {TITLE_PERIOD[code]}"
    elif code.startswith("c") and len(code) == 18:
        title += f" · {code[7:9]}.{code[5:7]}–{code[16:18]}.{code[14:16]}"
    elif a == "bank" and code != "last":
        title += f" · на {code[6:]}.{code[4:6]}"
    return title

