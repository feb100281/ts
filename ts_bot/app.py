# ts_bot/app.py
"""Обработка сообщений и кнопок бота Армении."""
from __future__ import annotations

import logging
import traceback
from datetime import date, datetime, timedelta

from . import fmt, periods, store, views
from . import sections as sec
from .fmt import esc
from .tg import Bot, Busy, TelegramError

log = logging.getLogger("ts_bot")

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
        if m.get("document") and store.is_admin(uid):
            return self.on_document(uid, chat, m["document"])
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

    def on_document(self, uid, chat, doc) -> None:
        from . import plans
        name = (doc.get("file_name") or "").lower()
        if not name.endswith((".xlsx", ".xlsm")):
            return self.bot.send(chat, "Я понимаю только Excel-файлы с планами (.xlsx).")
        self.wait.pop(uid, None)
        with Busy(self.bot, chat):
            try:
                data = self.bot.download(doc["file_id"])
                rows = plans.load_file(plans.DEFAULT, data)
                mrows = plans.load_months(plans.DEFAULT, data)
            except Exception as exc:  # noqa: BLE001
                return self.bot.send(chat, f"⚠️ Не получилось прочитать план: {esc(str(exc))}\n"
                                           "Возьмите шаблон: «🎯 План продаж» → «📥 Скачать планы / шаблон».")
        if not rows and not mrows:
            return self.bot.send(chat, "В файле не нашлось плана: колонки «Продажи без НДС» (недели) и "
                                       "«План без НДС» (месяцы) пустые.")
        store.log(uid, f"загрузила план: {len(rows)} недель, {len(mrows)} месяцев")
        lines = []
        if rows:
            first, last = min(r[0] for r in rows), max(r[0] for r in rows)
            lines.append(f"✅ Недельный план: {len(rows)} недель, {first:%d.%m.%Y} – {last + timedelta(days=6):%d.%m.%Y}")
        if mrows:
            lines.append("✅ План на месяц задан: " + ", ".join(
                f"{fmt.MONTHS[m_.month - 1]} {m_.year} — {fmt.mln(v)}" for m_, v in mrows))
        lines += ["", "Итог по месяцам, как его увидит сводка:"]
        today = views.today_am().replace(day=1)
        for i in range(-1, 5):
            m_ = periods.add_months(today, i)
            v, src = plans.month(plans.DEFAULT, m_)
            if v:
                lines.append(f"• {fmt.MONTHS[m_.month - 1]} {m_.year}: {fmt.mln(v)} "
                             f"<i>({'задан на месяц' if src == 'месяц' else 'из недель'})</i>")
        self.bot.send(chat, "\n".join(lines), kb([[("🎯 Планы", "ad:plan")]]))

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
        self.show(uid, chat, f"v:{key}:m")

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
        if not store.can(uid, {"trend": "sales", "stockd": "stock", "week": "summary", "month": "summary",
                               "order": "stock", "nocost": "sales", "plan": "summary"}.get(key, key)):
            raise PermissionError
        if key == "summary":
            day = None
            if b == "t":
                day = views.today_am()
            elif b.startswith("D"):
                day = date(int(b[1:5]), int(b[5:7]), int(b[7:9]))
            r = views.morning(cur, with_finance=bool(store.sections_of(uid) & sec.FINANCE), day=day)
            full = views.last_full_day(cur)
            rows = []
            if full:
                btn = []
                if (views.last_day(cur) or full) > full:
                    btn.append(("• Сегодня" if b == "t" else "Сегодня", "v:summary:t"))
                btn.append(("• Вчера" if b == "-" else "Вчера", "v:summary:-"))
                d2 = full - timedelta(days=1)
                btn.append((f"{d2:%d.%m}", f"v:summary:D{d2:%Y%m%d}"))
                rows.append(btn)
            rows.append([("📅 Другой день", "w:summary"), ("🗓 Итоги недели", "v:week:-"),
                         ("📆 Итоги месяца", "v:month:-")])
            if views.plan_of(views.today_am().replace(day=1)) or views.plan_of((full or views.today_am()).replace(day=1)):
                rows.append([("🎯 Выполнение плана", "v:plan:-")])
            rows.append(self.tools(payload, r, None, cur=True))
            return r, kb(rows), key
        if key in ("week", "month"):
            r = views.weekly(cur) if key == "week" else views.monthly(cur)
            return r, kb([[("☀️ Сводка", "v:summary:-"), ("🗓 Неделя" if key == "month" else "📆 Месяц",
                                                         "v:month:-" if key == "week" else "v:week:-")],
                          self.tools(payload, r, None, cur=True)]), "summary"
        if key == "plan":
            r = views.plan_view()
            return r, kb([[("☀️ Сводка", "v:summary:-")] + self.tools(payload, r, None)]), "summary"
        if key == "nocost":
            r = views.no_cost(cur)
            return r, kb([[("📊 Продажи", "v:sales:m"), ("📦 Остатки", "v:stock:-")] + self.tools(payload, r, None)]), "sales"
        if key == "order":
            r = views.order_list(cur)
            return r, kb([[("📦 Остатки", "v:stock:-")] + self.tools(payload, r, None, cur=True)]), "stock"
        if key == "trend":
            if not store.can(uid, "sales"):
                raise PermissionError
            r = views.trend(b, cur)
            names = {"day": "Дни", "week": "Недели", "month": "Месяцы"}
            rows = [[(("• " if g == b else "📈 ") + t, f"v:trend:{g}") for g, t in names.items()],
                    [("📊 Продажи за период", "v:sales:m")] + self.tools(payload, r, None, cur=True)]
            return r, kb(rows), "sales"
        if key == "stock":
            r = views.stock(cur)
            y = views.today_am() - timedelta(days=1)
            pm = y.replace(day=1) - timedelta(days=1)
            rows = [[("🧾 Список на дозаказ", "v:order:-"), ("❓ Без себестоимости", "v:nocost:-")],
                    [("📅 На конец вчера", f"v:stockd:{y:%Y%m%d}"), (f"На {pm:%d.%m}", f"v:stockd:{pm:%Y%m%d}"),
                     ("Другая дата", "w:stock")], self.tools(payload, r, None, cur=True)]
            return r, kb(rows), key
        if key == "stockd":
            d = date(int(b[:4]), int(b[4:6]), int(b[6:8]))
            r = views.stock_on(d, cur)
            return r, kb([[("📦 Остатки сейчас", "v:stock:-")] + self.tools(payload, r, None, cur=True)]), "stock"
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
        if key == "sales":
            rows.append([("📈 По дням", "v:trend:day"), ("📈 По неделям", "v:trend:week"),
                         ("📈 По месяцам", "v:trend:month")])
            rows.append([("❓ Продажи без себестоимости", "v:nocost:-")])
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
        if r.pngs:
            try:
                self.bot.album(chat, r.pngs)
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
            if rest == "stock":
                self.wait[uid] = ("stockday",)
                return self.bot.send(chat, "На конец какого дня показать остатки? Например <code>30.11.2026</code>.")
            if rest == "summary":
                self.wait[uid] = ("day",)
                return self.bot.send(chat, "За какой день сводка? Например <code>20.12</code> или <code>20.12.2026</code>.")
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
        if w[0] == "day":
            rng = periods.parse(text, date.today())
            if not rng:
                self.wait[uid] = w
                return self.bot.send(chat, "Не понял дату. Пример: <code>20.12</code>.")
            return self.show(uid, chat, f"v:summary:D{rng[1]:%Y%m%d}")
        if w[0] == "stockday":
            rng = periods.parse(text, date.today())
            if not rng:
                self.wait[uid] = w
                return self.bot.send(chat, "Не понял дату. Пример: <code>30.11.2026</code>.")
            return self.show(uid, chat, f"v:stockd:{rng[1]:%Y%m%d}")
        if w[0] == "plan" and store.is_admin(uid):
            from . import plans
            p_ = plans.parse_line(text, views.today_am())
            if not p_:
                self.wait[uid] = w
                return self.bot.send(chat, "Не понял. Месяц: <code>01.2027 25 млн</code>, неделя: <code>04.01.2027 5,9 млн</code>")
            kind_, d_, amt = p_
            if kind_ == "month":
                plans.set_month(plans.DEFAULT, d_, amt)
                what = f"месяц {d_:%m.%Y}"
            else:
                plans.set_week(plans.DEFAULT, d_, amt)
                what = f"неделя {d_:%d.%m}–{d_ + timedelta(days=6):%d.%m.%Y}"
            store.log(uid, f"план: {what} — {fmt.mln(amt) if amt else 'удалён'}")
            self.wait[uid] = w
            return self.bot.send(chat, f"✅ План, {what}: " + (f"<b>{fmt.mln(amt)}</b>" if amt else "удалён")
                                 + "\nМожно написать следующий.", kb([[("🎯 Планы", "ad:plan"), ("⚙️ Администрирование", "ad:menu")]]))
        if w[0] == "setting" and store.is_admin(uid):
            amt = _amount(text)
            if amt is None:
                self.wait[uid] = w
                return self.bot.send(chat, "Нужно число. Попробуйте ещё раз.")
            store.kv_set(w[1], str(amt))
            store.log(uid, f"настройка {w[1]} = {amt:g}")
            return self.bot.send(chat, "✅ Сохранено.", kb([[("🔔 Сигналы", "ad:sig"), ("⚙️ Администрирование", "ad:menu")]]))
        if w[0] == "pack" and store.is_admin(uid):
            store.kv_set("pack_words", text.strip()[:500])
            store.log(uid, "поменяла слова для упаковки")
            return self.bot.send(chat, f"Готово. Упаковкой считаю товары, где встречается: {esc(text.strip())}",
                                 kb([[("⚙️ Администрирование", "ad:menu")]]))
        if w[0] == "bank":
            rng = periods.parse(text, date.today())
            if not rng:
                self.wait[uid] = w
                return self.bot.send(chat, "Не понял дату. Пример: <code>30.11.2026</code>.")
            return self.show(uid, chat, f"v:bank:{rng[1]:%Y%m%d}")
        if w[0] == "invnote" and store.is_admin(uid):
            return self.send_invite(uid, chat, text.strip()[:80], w[1])

    def send_invite(self, uid, chat, name, keys) -> None:
        from . import cards
        code = store.create_invite(name, keys, uid)
        store.log(uid, f"создала приглашение «{name[:40]}»")
        link = f"https://t.me/{self.bot.username}?start={code}"
        until = (datetime.now() + timedelta(hours=24)).strftime("%d.%m %H:%M")
        feats = [sec.CARD[k_] for k_ in sec.CARD_ORDER if sec.CARD_KEYS[k_] & set(keys)]
        first = name.split(",")[0].split()[0] if name else ""
        caption = (f"{esc(first)}, приглашаю вас в нашего помощника по продажам и финансам 👋\n\n"
                   + "\n".join(f"• {esc(f)}" for f in feats)
                   + f"\n\n👉 <a href=\"{link}\"><b>Открыть бота</b></a> — бот сразу пустит вас.\n"
                   "<i>Ссылка одноразовая, действует сутки.</i>")
        markup = {"inline_keyboard": [[{"text": "🚀 Открыть бота", "url": link}]]}
        with Busy(self.bot, chat, "upload_photo"):
            try:
                png = cards.invite(name, feats, until, self.bot.username)
            except Exception as exc:  # noqa: BLE001
                log.warning("открытка: %s", exc)
                png = None
        if png:
            self.bot.photo(chat, "invite.png", png, caption, markup)
        else:
            self.bot.send(chat, caption, markup)
        self.bot.send(chat, "☝️ Перешлите это сообщение сотруднику. При пересылке Telegram убирает кнопку, "
                            "поэтому ссылка «Открыть бота» есть прямо в тексте открытки. "
                            "Когда он войдёт, вам придёт уведомление.", kb([[("⚙️ Администрирование", "ad:menu")]]))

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
                     [("🔗 Приглашения", "ad:invs"), ("🕘 Активность", "ad:act")],
                     [("🎯 План продаж", "ad:plan"), ("🔔 Сигналы", "ad:sig")],
                     [("🛍 Что считать упаковкой", "ad:pack"), ("🤖 Аватар бота", "ad:ava")]])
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
                                            "Напишите имя и фамилию сотрудника — так будет подписана открытка. "
                                            "Например: <i>Ани Саргсян, директор магазина</i>")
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
        if cmd == "plan":
            from . import plans
            co = plans.DEFAULT
            today = views.today_am()
            lines = [f"🎯 <b>План продаж · {plans.COMPANIES[co]}</b> (выручка без НДС, драмы)", ""]
            for i in (-1, 0, 1, 2):
                m_ = periods.add_months(today.replace(day=1), i)
                p_, src = plans.month(co, m_)
                lines.append(f"{fmt.MONTHS[m_.month - 1].capitalize()} {m_.year}: "
                             + (f"<b>{fmt.mln(p_)}</b> <i>({'задан на месяц' if src == 'месяц' else 'из недель'})</i>" if p_ else "не задан"))
            wk = plans.week(co, today)
            mon = plans.monday(today)
            lines.append(f"Эта неделя {mon:%d.%m}–{mon + timedelta(days=6):%d.%m}: " + (f"<b>{fmt.mln(wk)}</b>" if wk else "не задана"))
            lines += ["", "<b>Как задать план</b>",
                      "• прислать Excel с недельным планом — свой шаблон или их файл «Розница по неделям»;",
                      "• или написать сообщением: месяц — <code>01.2027 25,1 млн</code>, "
                      "неделя (любой её день) — <code>04.01.2027 5,9 млн</code>;",
                      "• удалить: <code>01.2027 0</code>.", "",
                      "Если план месяца не задан отдельно, он считается из недель. Если плана нет — в сводке его не видно."]
            self.wait[uid] = ("plan",)
            return self.bot.send(chat, "\n".join(lines), kb([[("📥 Скачать планы / шаблон", "ad:planx")],
                                                              [("⚙️ Администрирование", "ad:menu")]]))
        if cmd == "planx":
            with Busy(self.bot, chat, "upload_document"):
                name, data = views.plans_xlsx()
            self.bot.document(chat, name, data, caption="Планы и факт по неделям и месяцам. Этот же файл — шаблон: "
                                                       "заполните «Продажи без НДС» и «% GM» и пришлите его боту.")
            return
        if cmd == "sig":
            from . import signals
            c_ = signals.settings()
            text = ("🔔 <b>Сигналы в течение дня</b> — проверка каждый час с 11:20 до 21:20 по Еревану\n\n"
                    f"📉 Продажи ниже обычного: если к часу дня выручка меньше <b>{c_['low_pct']:.0f}%</b> от обычной "
                    f"для этого дня недели, проверяю с <b>{c_['from_hour']}:00</b>\n"
                    f"🔥 Закончился хит: среди <b>{c_['hits']}</b> самых продаваемых артикулов\n"
                    f"💵 Касса больше лимита: " + (f"<b>{fmt.money(c_['cash_limit'])}</b>" if c_["cash_limit"] else "лимит не задан — не проверяю")
                    + f"\n🧾 Запас для списка на дозаказ: <b>{views.order_days()} дн.</b>\n\n"
                    f"Получателей: {len(signals.recipients())} (раздел «Сигналы днём» в правах)")
            return self.bot.edit(chat, mid, text, kb([
                [("Порог продаж, %", "ad:sv:sig_low_pct"), ("С какого часа", "ad:sv:sig_from_hour")],
                [("Лимит кассы", "ad:sv:sig_cash_limit"), ("Сколько хитов", "ad:sv:sig_hits")],
                [("Запас для дозаказа", "ad:sv:order_days")], [("← Назад", "ad:menu")]]))
        if cmd == "sv":
            hint = {"sig_low_pct": "порог в процентах, например <code>70</code>",
                    "sig_from_hour": "час по Еревану, например <code>15</code>",
                    "sig_cash_limit": "лимит кассы в драмах, например <code>3 млн</code> (<code>0</code> — не проверять)",
                    "sig_hits": "сколько самых продаваемых артикулов следить, например <code>30</code>",
                    "order_days": "на сколько дней считать запас, например <code>30</code>"}[arg]
            self.wait[uid] = ("setting", arg)
            return self.bot.send(chat, f"Напишите {hint}.")
        if cmd == "pack":
            self.wait[uid] = ("pack",)
            return self.bot.send(chat, "🛍 Упаковку (пакеты и т.п.) показываю отдельно и не считаю в штуках товара.\n"
                                       f"Сейчас упаковка — товары, у которых артикул начинается с одного из слов "
                                       f"или это слово целиком есть в названии: "
                                       f"<code>{esc(', '.join(views.pack_words()))}</code>\n\n"
                                       "Пришлите новый список через запятую — или нажмите любой раздел, чтобы оставить как есть.")
        if cmd == "ava":
            from . import cards
            self.bot.photo(chat, "avatar.png", cards.avatar(),
                           "Аватар бота. Сохраните картинку и отправьте её в @BotFather командой /setuserpic.")
            return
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


def _amount(text: str) -> float | None:
    from .plans import parse_amount
    return parse_amount(text)


def _describe(payload: str) -> str:
    kind, a, b = (payload.split(":", 2) + ["", ""])[:3]
    if kind == "a":
        title = f"Бренды и категории · {dict(DIM_BTN).get(a, a)}"
        code = b
    else:
        title, code = ({"trend": "Динамика продаж", "stockd": "Остатки на дату", "week": "Итоги недели",
                        "month": "Итоги месяца", "order": "Список на дозаказ",
                        "nocost": "Без себестоимости", "plan": "Выполнение плана"}.get(a) or sec.TITLE.get(a, a)), b
    if code in TITLE_PERIOD:
        title += f" · {TITLE_PERIOD[code]}"
    elif code.startswith("c") and len(code) == 18:
        title += f" · {code[7:9]}.{code[5:7]}–{code[16:18]}.{code[14:16]}"
    elif a == "bank" and code != "last":
        title += f" · на {code[6:]}.{code[4:6]}"
    return title

