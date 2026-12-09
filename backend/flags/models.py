"""Флаги функций: всё новое после золотого тега golden-1 включается отдельным переключателем на пульте.

Строки в таблице появляются только при первом включении; нет строки — флаг выключен. С выключенными флагами
стенд ведёт себя так же, как golden-1.
"""
from django.db import models


class FeatureFlag(models.Model):
    key = models.CharField(max_length=40, unique=True)
    enabled = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.key}={'on' if self.enabled else 'off'}"
