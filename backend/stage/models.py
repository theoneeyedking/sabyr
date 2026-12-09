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
    # Адрес стенда для телефонов (его кодирует QR). Задаётся на ходу — например, `make stage-up` записывает сюда
    # адрес туннеля; пусто — STAGE_PUBLIC_URL из окружения, а без него — адрес, по которому открыт экран сцены
    public_url = models.CharField(max_length=200, blank=True, default="")
    # Что на проекторе: сцена (QR, телефон добровольца, реестр) или кабинет банка (лента остановленных переводов)
    view = models.CharField(max_length=8, default="scene")
    # Тихие звуки экрана сцены (звонок, пауза, «записано в блок») — выключатель на пульте
    sound = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)


class DemoSession(models.Model):
    stage = models.ForeignKey(Stage, on_delete=models.CASCADE, related_name="sessions")
    device_id = models.CharField(max_length=64, blank=True, db_index=True)
    client = models.OneToOneField("bank.Client", on_delete=models.CASCADE, related_name="demo_session")
    trusted = models.OneToOneField("bank.Client", on_delete=models.CASCADE, related_name="demo_trusted_session")
    scam_account = models.OneToOneField("bank.Account", on_delete=models.CASCADE, related_name="demo_session")
    on_call = models.BooleanField(default=False)
    # Сигнал от самого телефона (приложение для Android с нативным модулем), а не с пульта:
    # device_native — телефон умеет сообщать о звонке, device_call — звонок идёт сейчас, с device_call_at
    device_native = models.BooleanField(default=False)
    device_call = models.BooleanField(default=False)
    device_call_at = models.DateTimeField(null=True, blank=True)
    # Когда закончился последний звонок (кнопка пульта или сам телефон) — для правила «трубку положили»
    call_ended_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
