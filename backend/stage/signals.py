"""Изменения переводов, ответов ассистента, доверенного лица и реестра → событие на пульт и телефон сессии."""
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from assistant.models import AssistantMessage
from bank.models import Transfer
from ledgerclient.models import LedgerOutbox, WarningEvidence
from trusted.models import TrustedRequest


def _owners_of_transfer(transfer_id) -> set[int]:
    row = Transfer.objects.filter(id=transfer_id).values_list(
        "sender_account__owner_id", "recipient_account__owner_id").first()
    return {x for x in (row or ()) if x}


def _notify(owner_ids: set[int]) -> None:
    if not owner_ids:
        return
    from .models import DemoSession

    if not DemoSession.objects.exists():   # обычный режим без сцены — ничего не делаем
        return
    from .services import notify_client_change

    transaction.on_commit(lambda: notify_client_change(owner_ids))


@receiver(post_save, sender=Transfer)
def _transfer_saved(sender, instance, **kwargs):
    _notify(_owners_of_transfer(instance.id))


@receiver(post_save, sender=AssistantMessage)
@receiver(post_save, sender=TrustedRequest)
@receiver(post_save, sender=WarningEvidence)
def _related_saved(sender, instance, **kwargs):
    _notify(_owners_of_transfer(instance.transfer_id))


@receiver(post_save, sender=LedgerOutbox)
def _outbox_saved(sender, instance, **kwargs):
    # запись ушла в реестр (или не ушла) — пульт показывает txId
    from .models import DemoSession

    if not DemoSession.objects.exists():
        return
    t_hash = instance.payload.get("transfer_hash")
    acc_hash = instance.payload.get("account_hash")
    owners: set[int] = set()
    if t_hash:
        ev = WarningEvidence.objects.filter(transfer_hash=t_hash).values_list("transfer_id", flat=True).first()
        if ev:
            owners = _owners_of_transfer(ev)
    elif acc_hash:
        from ledgerclient.models import KnownFlag

        acc = KnownFlag.objects.filter(account_hash=acc_hash).exclude(account=None).values_list(
            "account__owner_id", flat=True).first()
        if acc:
            owners = {acc}
    _notify(owners)
