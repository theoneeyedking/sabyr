from django.apps import AppConfig


class FeaturesConfig(AppConfig):
    """Функции, добавленные после золотого тега golden-1. Каждая — отдельным модулем и за своим флагом;
    основной путь (оценка риска, пауза, доверенное лицо, реестр) эти модули только читают."""

    name = "features"
    default_auto_field = "django.db.models.BigAutoField"
