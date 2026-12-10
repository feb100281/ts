from django.core.management.base import BaseCommand

from sales.name_translate import translate_new


class Command(BaseCommand):
    help = "Перевести на русский новые наименования розничных продаж (Армения)"

    def add_arguments(self, parser):
        parser.add_argument("--redo", action="store_true",
                            help="Перевести заново все автопереводы (ручные правки не трогаются)")

    def handle(self, *args, redo=False, **opts):
        translate_new(log=self.stdout.write, redo=redo)
