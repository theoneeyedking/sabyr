"""Таблицы новых функций. Только новые таблицы: существующие не меняются, поэтому код золотых тегов
продолжает работать с той же базой."""
from django.db import models


class CallCenterStatus(models.Model):
    """Что отвечает колл-центр банка на вопрос «вы сейчас звоните этому клиенту?» — для сцены живого демо.

    Точка интеграции: в банке сюда приходит ответ настоящего колл-центра (исходящие звонки операторов).
    На стенде значение переключает ведущий с пульта — это подписано на пульте и в ответе API (`source`).
    """
    stage = models.OneToOneField("stage.Stage", on_delete=models.CASCADE, related_name="callcenter")
    bank_calling = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)


class SessionScenario(models.Model):
    """Сценарий демо-сессии, выбранный с пульта (B6 «Фейковый магазин»). Нет строки — основной сценарий."""
    session = models.OneToOneField("stage.DemoSession", on_delete=models.CASCADE, related_name="scenario")
    kind = models.CharField(max_length=32)
    updated_at = models.DateTimeField(auto_now=True)
