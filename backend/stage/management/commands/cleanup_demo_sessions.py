from datetime import timedelta

from django.core.management.base import BaseCommand

from stage.services import cleanup


class Command(BaseCommand):
    help = "Удаляет демо-сессии сцены старше N часов (можно ставить в cron)"

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=float, default=6)

    def handle(self, *args, **opts):
        n = cleanup(timedelta(hours=opts["hours"]))
        self.stdout.write(f"Удалено сессий: {n}")
