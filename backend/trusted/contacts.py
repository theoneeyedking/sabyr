"""Доверенное лицо клиента: привязка, смена и отвязка с задержкой.

Частый ход мошенника — уговорить жертву во время звонка убрать доверенное лицо («сын тоже под следствием»)
или поставить вместо него «сотрудника банка». Поэтому смена и отвязка вступают в силу через
SABYR_TRUSTED_CHANGE_HOURS (по умолчанию 24 ч, как у Altyn Bank); всё это время переводы по-прежнему проверяет
прежнее доверенное лицо. Первая привязка и исправление свежей (до 15 минут) — сразу: это не ослабляет защиту.
Задержка применяется лениво — при любом чтении (active_contact).
"""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import TrustedContact

FRESH = timedelta(minutes=15)


def _delay() -> timedelta:
    return timedelta(hours=settings.SABYR["TRUSTED_CHANGE_HOURS"])


def _clear(c: TrustedContact) -> None:
    c.pending_trusted, c.pending_relation, c.pending_remove, c.pending_at = None, "", False, None


def active_contact(client) -> TrustedContact | None:
    """Действующая привязка; отложенная смена применяется, если её срок наступил."""
    c = TrustedContact.objects.select_related("trusted", "pending_trusted").filter(client=client).first()
    if c is None or c.pending_at is None or timezone.now() < c.pending_at:
        return c
    if c.pending_remove:
        c.delete()
        return None
    c.trusted, c.relation = c.pending_trusted, c.pending_relation
    c.created_at = timezone.now()
    _clear(c)
    c.save()
    return c


def _fresh(c: TrustedContact) -> bool:
    return timezone.now() - c.created_at < FRESH


def change(client, trusted, relation: str) -> TrustedContact:
    c = active_contact(client)
    if c is None:
        return TrustedContact.objects.create(client=client, trusted=trusted, relation=relation)
    if c.trusted_id == trusted.id or _fresh(c):
        c.trusted, c.relation = trusted, relation   # тот же человек или исправление опечатки — сразу
        _clear(c)
    else:
        c.pending_trusted, c.pending_relation, c.pending_remove = trusted, relation, False
        c.pending_at = timezone.now() + _delay()
    c.save()
    return c


def remove(client) -> None:
    c = active_contact(client)
    if c is None:
        return
    if _fresh(c):
        c.delete()
        return
    _clear(c)
    c.pending_remove, c.pending_at = True, timezone.now() + _delay()
    c.save()


def cancel_pending(client) -> TrustedContact | None:
    c = active_contact(client)
    if c is not None and c.pending_at:
        _clear(c)
        c.save()
    return c


def contact_json(c: TrustedContact | None) -> dict | None:
    if c is None:
        return None
    pending = None
    if c.pending_at:
        pending = {"action": "remove" if c.pending_remove else "change", "effective_at": c.pending_at.isoformat(),
                   "name": c.pending_trusted.full_name if c.pending_trusted else "",
                   "phone": c.pending_trusted.phone if c.pending_trusted else ""}
    return {"name": c.trusted.full_name, "relation": c.relation, "phone": c.trusted.phone, "pending": pending}
