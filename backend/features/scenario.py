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
from intervention.services import InterventionError
from stage.models import DemoSession, Stage

from .models import SessionScenario

FAKE_SHOP = "fake_shop"
PREPAYMENT = Decimal("45000")   # предоплата за товар — в пределах обычных трат героини


def set_scenario(stage: Stage, kind: str) -> DemoSession:
    from stage import services as stage_services   # stage импортирует features внутри функций — и мы так же

    session = stage_services.pinned_session(stage)
    if kind == FAKE_SHOP:
        if session.on_call or session.device_call:
            # посреди звонка сценарий не включаем: иначе случайное нажатие сняло бы запрет подтверждения
            raise InterventionError("call_active", "Сначала завершите звонок", status=409)
        if SessionScenario.objects.filter(session=session).exclude(kind=FAKE_SHOP).exists():
            # у сессии один сценарий: молча выключить теневой режим нельзя — клиент получил бы паузу
            raise InterventionError("scenario_active", "Сначала выключите теневой режим", status=409)
        # звонка нет и не было: иначе сработало бы правило «трубку положили», а сценарий — про схему без звонка
        session.on_call = False
        session.call_ended_at = None
        session.save(update_fields=["on_call", "call_ended_at"])
        SessionScenario.objects.update_or_create(session=session, defaults={"kind": FAKE_SHOP})
        sid0 = session.id
        transaction.on_commit(lambda: stage_services.send_session(sid0, {"type": "signals", "on_call": False}))
    else:
        SessionScenario.objects.filter(session=session, kind=FAKE_SHOP).delete()
    sid, stage_id = session.id, stage.id
    transaction.on_commit(lambda: stage_services.send_session(sid, {"type": "changed"}))
    transaction.on_commit(lambda: stage_services.broadcast_stage(stage_id))
    return session


def clear(session: DemoSession | None = None) -> None:
    rows = SessionScenario.objects.filter(kind=FAKE_SHOP)
    if session is not None:
        rows = rows.filter(session=session)
    rows.delete()


def stage_view(stage: Stage) -> dict:
    row = (SessionScenario.objects.filter(session_id=stage.pinned_id, kind=FAKE_SHOP).first()
           if stage.pinned_id else None)
    return {"kind": row.kind if row else None}


def client_view(client: Client) -> dict:
    """Что телефону подставить в форму перевода. Получатель — тот же счёт сессии, что и в основном сценарии."""
    row = (SessionScenario.objects.select_related("session__scam_account", "session__stage")
           .filter(session__client=client, kind=FAKE_SHOP).first())
    # сценарий действует только для сессии «на экране»: сняли с экрана — телефон возвращается к основному
    if row is None or row.session.stage.pinned_id != row.session_id:
        return {"kind": None}
    return {"kind": row.kind, "amount": str(PREPAYMENT), "recipient": row.session.scam_account.number}
