"""Утренняя рассылка бота Армении (таймер am-bot-daily, 7:30 МСК)."""
import logging
import os
from datetime import date

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Разослать утреннюю сводку по Армении"

    def add_arguments(self, parser):
        parser.add_argument("--preview", action="store_true", help="только администраторам, без отметки о рассылке")
        parser.add_argument("--force", action="store_true", help="разослать, даже если сегодня уже было")

    def handle(self, *args, **opts):
        from am_bot import store
        from am_bot.daily import broadcast
        from am_bot.tg import Bot

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        bot = Bot(os.getenv("AM_BOT_TOKEN", ""))
        bot.me()
        if opts["preview"]:
            res = broadcast(bot, sorted(store.admins()), mark=False, preview=True)
        else:
            if store.kv_get("mail_day") == date.today().isoformat() and not opts["force"]:
                self.stdout.write("Сегодня рассылка уже была (--force, чтобы повторить).")
                return
            res = broadcast(bot, store.mail_recipients(), mark=True)
        self.stdout.write(f"Доставлено {res['ok']} из {res['all']}"
                          + (f"; не доставлено: {', '.join(res['failed'])}" if res["failed"] else ""))
