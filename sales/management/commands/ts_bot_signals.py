"""Сигналы бота в течение дня (таймер ts-bot-signals, раз в час после загрузки из хранилища)."""
import logging
import os

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Проверить продажи, хиты и кассу и отправить сигналы в бот"

    def handle(self, *args, **opts):
        from ts_bot.signals import run
        from ts_bot.tg import Bot

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        bot = Bot(os.getenv("TS_BOT_TOKEN", ""))
        self.stdout.write(f"Сигналов отправлено: {run(bot)}")
