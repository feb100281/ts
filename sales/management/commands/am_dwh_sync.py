from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = ("Армения, оперативные данные: загрузка из хранилища TrendSetter DWH в схему am_dwh и пересборка "
            "витрин. Без ключей — только изменившиеся чеки и возвраты; --full — всё заново (ночью).")

    def add_arguments(self, parser):
        parser.add_argument("--full", action="store_true", help="Перезагрузить все таблицы целиком")

    def handle(self, *args, **opts):
        from sales.am_dwh.sync import run
        try:
            run(full=opts["full"], log=lambda s: self.stdout.write(s))
        except Exception as e:
            raise CommandError(f"Загрузка из хранилища не удалась: {e}")
        if opts["full"]:                       # новые армянские наименования — перевод на русский
            try:
                from sales.name_translate import translate_new
                translate_new(log=lambda s: self.stdout.write(s))
            except Exception as e:  # noqa: BLE001
                self.stdout.write(f"Переводы наименований: {e}")
