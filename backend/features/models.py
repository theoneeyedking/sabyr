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


class Safe(models.Model):
    """E7. «Сейф»: сумма, которую клиент запретил переводить без паузы 24 часа и доверенного лица."""
    client = models.OneToOneField("bank.Client", on_delete=models.CASCADE, related_name="safe")
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    # отложенное уменьшение (0 — убрать сейф): вступает в силу в pending_at
    pending_amount = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    pending_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class AnalystLabel(models.Model):
    """E9. Метка аналитика антифрод-отдела у перевода: подтверждено или ложное срабатывание."""
    transfer = models.OneToOneField("bank.Transfer", on_delete=models.CASCADE, related_name="analyst_label")
    label = models.CharField(max_length=16)        # confirmed | false_positive
    updated_at = models.DateTimeField(auto_now=True)


class Heartbeat(models.Model):
    """D1. Отметка служебного процесса стенда (сторож туннеля): когда отмечался в последний раз и что сообщил."""
    name = models.CharField(max_length=32, unique=True)
    detail = models.JSONField(default=dict)
    at = models.DateTimeField(auto_now=True)


class CheckKey(models.Model):
    """Ключ повтора запроса проверки перевода (флаг auto_retry): по нему повтор получает тот же перевод."""
    # db_constraint=False: прежняя («золотая») версия кода этой таблицы не знает и при сбросе демо строки не удалит —
    # с ограничением в базе её удаление клиентов и переводов падало бы. Осиротевшая строка безвредна.
    client = models.ForeignKey("bank.Client", on_delete=models.CASCADE, related_name="check_keys", db_constraint=False)
    key = models.CharField(max_length=64)
    transfer = models.OneToOneField("bank.Transfer", on_delete=models.CASCADE, related_name="check_key",
                                    db_constraint=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["client", "key"], name="check_key_once_per_client")]
