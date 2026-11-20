"""Живое демо на сцене: пульт создаёт «сцену» с кодом в QR, каждый вход по QR — отдельная демо-сессия.

У сессии свои копии героев сценария (Гульнара, её доверенное лицо Данияр, счёт мошенника), поэтому прогоны
не мешают друг другу: у копии счёта мошенника новый номер, а значит и новый хэш в межбанковском реестре.
"""
import secrets

from django.db import models


def new_stage_code() -> str:
    return secrets.token_urlsafe(6)


class Stage(models.Model):
    code = models.CharField(max_length=16, unique=True, default=new_stage_code)
    lang = models.CharField(max_length=2, default="ru")
    # Сессия, за которой следят пульт и экран сцены (первая после сброса; переключается с пульта)
    pinned = models.ForeignKey("DemoSession", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class DemoSession(models.Model):
    stage = models.ForeignKey(Stage, on_delete=models.CASCADE, related_name="sessions")
    device_id = models.CharField(max_length=64, blank=True, db_index=True)
    client = models.OneToOneField("bank.Client", on_delete=models.CASCADE, related_name="demo_session")
    trusted = models.OneToOneField("bank.Client", on_delete=models.CASCADE, related_name="demo_trusted_session")
    scam_account = models.OneToOneField("bank.Account", on_delete=models.CASCADE, related_name="demo_session")
    on_call = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
