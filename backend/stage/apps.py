from django.apps import AppConfig


class StageConfig(AppConfig):
    name = "stage"
    verbose_name = "Живое демо на сцене"

    def ready(self):
        from . import signals  # noqa: F401 — подписка на изменения переводов для пульта и телефона
