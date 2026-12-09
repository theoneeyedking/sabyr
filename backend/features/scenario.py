"""B6. Сценарий «Фейковый магазин» (флаг fake_shop): кнопка на пульте переводит сессию «на экране» в схему без
звонка — предоплата продавцу из соцсети.

Ничего не подстраивается под ответ: звонка нет, отправитель спокоен, сумма небольшая. Перевод ловит модель
получателя (новый счёт, быстрый вывод, всплеск входящих) — тем же кодом оценки, что и в основном сценарии.
Кнопка делает только три вещи: снимает «идёт звонок» и след недавнего звонка у сессии, запоминает сценарий
и сообщает телефону сумму предоплаты для формы перевода.
"""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction

from bank.models import Client
from stage.models import DemoSession, Stage

from .models import SessionScenario

FAKE_SHOP = "fake_shop"
PREPAYMENT = Decimal("45000")   # предоплата за товар — в пределах обычных трат героини


def set_scenario(stage: Stage, kind: str) -> DemoSession:
    from stage import services as stage_services   # stage импортирует features внутри функций — и мы так же

    session = stage_services.pinned_session(stage)
    if kind == FAKE_SHOP:
        # звонка нет и не было: иначе сработало бы правило «трубку положили», а сценарий — про схему без звонка
        session.on_call = False
        session.call_ended_at = None
        session.save(update_fields=["on_call", "call_ended_at"])
        SessionScenario.objects.update_or_create(session=session, defaults={"kind": FAKE_SHOP})
    else:
        SessionScenario.objects.filter(session=session).delete()
    sid, stage_id = session.id, stage.id
    transaction.on_commit(lambda: stage_services.send_session(sid, {"type": "signals", "on_call": False}))
    transaction.on_commit(lambda: stage_services.send_session(sid, {"type": "changed"}))
    transaction.on_commit(lambda: stage_services.broadcast_stage(stage_id))
    return session


def clear() -> None:
    SessionScenario.objects.all().delete()


def stage_view(stage: Stage) -> dict:
    row = SessionScenario.objects.filter(session_id=stage.pinned_id).first() if stage.pinned_id else None
    return {"kind": row.kind if row else None}


def client_view(client: Client) -> dict:
    """Что телефону подставить в форму перевода. Получатель — тот же счёт сессии, что и в основном сценарии."""
    row = SessionScenario.objects.select_related("session__scam_account").filter(session__client=client).first()
    if row is None:
        return {"kind": None}
    return {"kind": row.kind, "amount": str(PREPAYMENT), "recipient": row.session.scam_account.number}
