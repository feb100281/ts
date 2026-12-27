"""Telegram-бот Армении: продажи и финансы (long polling)."""
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor

from django.core.management.base import BaseCommand
from django.db import close_old_connections

COMMANDS = [("menu", "Главное меню"), ("help", "Что умеет бот")]


class Command(BaseCommand):
    help = "Telegram-бот Армении (AM_BOT_TOKEN, AM_BOT_ADMINS в .env)"

    def handle(self, *args, **opts):
        from am_bot.app import App
        from am_bot.tg import Bot, TelegramUnreachable

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        log = logging.getLogger("am_bot")
        bot = Bot(os.getenv("AM_BOT_TOKEN", ""))
        me = bot.me()
        bot.set_commands(COMMANDS)
        log.info("бот @%s запущен", me.get("username"))
        app = App(bot)
        try:                                   # прогрев витрин, чтобы первый ответ был быстрым
            from gear.app.am_ops import data
            data.load()
        except Exception as exc:  # noqa: BLE001
            log.warning("прогрев: %s", exc)
        pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="upd")

        def run(u):
            try:
                app.handle(u)
            finally:
                close_old_connections()

        offset = None
        while True:
            try:
                for u in bot.updates(offset):
                    offset = u["update_id"] + 1
                    pool.submit(run, u)
            except TelegramUnreachable as exc:
                log.warning("%s — повтор через 10 с", exc)
                time.sleep(10)
            except Exception as exc:  # noqa: BLE001
                log.error("getUpdates: %s", exc)
                time.sleep(5)
