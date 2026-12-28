# ts_bot/tg.py
"""Клиент Telegram Bot API на requests (прокси — TELEGRAM_PROXY, как у других ботов проекта)."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

log = logging.getLogger("ts_bot")


class TelegramError(RuntimeError):
    pass


class TelegramUnreachable(TelegramError):
    pass


class Bot:
    def __init__(self, token: str):
        if not token:
            raise TelegramError("TS_BOT_TOKEN не задан в .env")
        self.base = f"https://api.telegram.org/bot{token}/"
        self.http = requests.Session()
        proxy = (os.getenv("TELEGRAM_PROXY") or "").strip()
        if proxy:
            self.http.proxies = {"http": proxy, "https": proxy}
        self._bg = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tg-bg")
        self.username = ""

    def _post(self, method, **kw):
        try:
            return self.http.post(self.base + method, **kw)
        except requests.ConnectionError:
            raise TelegramUnreachable(f"{method}: нет связи с api.telegram.org") from None
        except requests.Timeout:
            raise TelegramUnreachable(f"{method}: api.telegram.org не отвечает") from None

    def call(self, method: str, timeout: float = 30, files=None, **params):
        data = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                for k, v in params.items() if v is not None}
        resp = self._post(method, data=data, files=files, timeout=timeout)
        try:
            body = resp.json()
        except ValueError:
            raise TelegramUnreachable(f"{method}: ответ не от Telegram (HTTP {resp.status_code})") from None
        if not body.get("ok"):
            raise TelegramError(f"{method}: {body.get('description')}")
        return body["result"]

    def me(self):
        res = self.call("getMe")
        self.username = res.get("username", "")
        return res

    def updates(self, offset, wait: int = 50):
        data = {"timeout": wait, "allowed_updates": json.dumps(["message", "callback_query"])}
        if offset is not None:
            data["offset"] = offset
        resp = self._post("getUpdates", data=data, timeout=wait + 10)
        try:
            body = resp.json()
        except ValueError:
            raise TelegramUnreachable("getUpdates: ответ не от Telegram") from None
        if not body.get("ok"):
            raise TelegramError(f"getUpdates: {body.get('description')}")
        return body["result"]

    def set_commands(self, commands):
        try:
            self.call("setMyCommands", commands=[{"command": c, "description": d} for c, d in commands])
        except TelegramError as exc:
            log.warning("setMyCommands: %s", exc)

    def send(self, chat, text, markup=None, silent: bool = False):
        return self.call("sendMessage", chat_id=chat, text=text, parse_mode="HTML", reply_markup=markup,
                         disable_web_page_preview=True, disable_notification=silent or None)

    def edit(self, chat, message_id, text, markup=None):
        try:
            return self.call("editMessageText", chat_id=chat, message_id=message_id, text=text,
                             parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)
        except TelegramError as exc:
            if "not modified" not in str(exc):
                raise

    def delete(self, chat, message_id):
        try:
            self.call("deleteMessage", chat_id=chat, message_id=message_id)
        except TelegramError:
            pass

    def _later(self, method, **params):
        def run():
            try:
                self.call(method, timeout=10, **params)
            except TelegramError:
                pass
        self._bg.submit(run)

    def answer(self, callback_id, text=""):
        self._later("answerCallbackQuery", callback_query_id=callback_id, text=text or None)

    def action(self, chat, action="typing"):
        self._later("sendChatAction", chat_id=chat, action=action)

    def photo(self, chat, filename, data: bytes, caption="", markup=None, silent: bool = False):
        return self.call("sendPhoto", timeout=120, chat_id=chat, caption=caption or None, parse_mode="HTML",
                         reply_markup=markup, disable_notification=silent or None,
                         files={"photo": (filename, data, "image/png")})

    def download(self, file_id: str) -> bytes:
        """Скачать файл, присланный боту; через прокси бывает медленно — три попытки."""
        last = None
        for attempt in range(3):
            try:
                info = self.call("getFile", timeout=90, file_id=file_id)
                url = self.base.replace("/bot", "/file/bot", 1) + info["file_path"]
                resp = self.http.get(url, timeout=180)
                if resp.status_code == 200 and resp.content:
                    return resp.content
                last = TelegramError(f"файл не скачался (HTTP {resp.status_code})")
            except (TelegramUnreachable, requests.RequestException) as exc:
                last = exc
            time.sleep(3 * (attempt + 1))
        raise TelegramUnreachable(f"не удалось скачать файл из Telegram: {last}")

    def album(self, chat, images: list[bytes], silent: bool = False):
        """Несколько картинок одним сообщением-альбомом."""
        if len(images) == 1:
            return self.photo(chat, "chart.png", images[0], silent=silent)
        media = [{"type": "photo", "media": f"attach://p{i}"} for i in range(len(images))]
        files = {f"p{i}": (f"p{i}.png", b, "image/png") for i, b in enumerate(images)}
        return self.call("sendMediaGroup", timeout=120, chat_id=chat, media=media,
                         disable_notification=silent or None, files=files)

    def document(self, chat, filename, data: bytes, caption="", silent: bool = False,
                 mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"):
        return self.call("sendDocument", timeout=180, chat_id=chat, caption=caption or None, parse_mode="HTML",
                         disable_notification=silent or None, files={"document": (filename, data, mime)})


class Busy:
    """«Печатает…», пока готовится ответ."""

    def __init__(self, bot: Bot, chat: int, action: str = "typing"):
        self.bot, self.chat, self.action = bot, chat, action
        self._stop = threading.Event()

    def __enter__(self):
        self.bot.action(self.chat, self.action)
        threading.Thread(target=self._loop, daemon=True).start()
        return self

    def _loop(self):
        while not self._stop.wait(4.5):
            self.bot.action(self.chat, self.action)

    def __exit__(self, *exc):
        self._stop.set()
        return False
