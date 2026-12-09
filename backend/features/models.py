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


class ShadowDecision(models.Model):
    """E1. Теневой режим: что Sabyr решил бы по переводу, который клиенту показали как обычный."""
    transfer = models.OneToOneField("bank.Transfer", on_delete=models.CASCADE, related_name="shadow")
    score = models.PositiveSmallIntegerField()
    level = models.CharField(max_length=8)          # какой уровень был бы: medium — предупреждение, high — пауза
    scheme = models.CharField(max_length=32, blank=True)
    detail = models.JSONField(default=dict)         # причины и оценки сторон, как их вернула модель
    created_at = models.DateTimeField(auto_now_add=True)


class RecipientReport(models.Model):
    """E3. Владелец счёта, похожего на транзитный, сообщил банку: «это не мои операции»."""
    account = models.OneToOneField("bank.Account", on_delete=models.CASCADE, related_name="owner_report")
    detail = models.JSONField(default=dict)         # что клиент видел в предупреждении в момент сообщения
    created_at = models.DateTimeField(auto_now_add=True)


class ScamReport(models.Model):
    """E4. «Меня обманули»: клиент сообщил, что состоявшийся перевод ушёл мошеннику."""
    transfer = models.OneToOneField("bank.Transfer", on_delete=models.CASCADE, related_name="scam_report")
    created_at = models.DateTimeField(auto_now_add=True)


class SpeechClip(models.Model):
    """E6. Озвученная реплика помощника: синтезируется один раз, дальше отдаётся из базы."""
    message = models.OneToOneField("assistant.AssistantMessage", on_delete=models.CASCADE, related_name="speech")
    lang = models.CharField(max_length=2)
    mime = models.CharField(max_length=32)
    audio = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)
