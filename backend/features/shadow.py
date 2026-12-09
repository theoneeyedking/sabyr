"""E1. Теневой режим (флаг shadow_mode): Sabyr считает риск и записывает решение, а клиент ничего не видит.

Так начинается пилот в банке: защита работает «в тени», перевод идёт как обычно, а банк потом сравнивает,
что Sabyr остановил бы, с тем, что случилось на самом деле.

Единственная точка в основном пути — `intercept` в `intervention.services.check_transfer`: для клиента в
теневом режиме решение модели сохраняется здесь (`ShadowDecision`), а перевод оформляется как обычный, без
предупреждения, паузы, запроса доверенному лицу и записи в журнал доказательств (предупреждения не было —
доказывать нечего). Оценка риска при этом та же самая.

На сцене режим включается с пульта для сессии «на экране»; «теневой прогон» — тот же перевод героини,
проведённый стендом в теневом режиме, чтобы показать журнал без участия телефона.
"""
from __future__ import annotations

from contextvars import ContextVar
from decimal import Decimal

from django.db import transaction

from bank.models import Client, Transfer
from intervention.schemes import scheme_info
from intervention.services import InterventionError
from stage.models import DemoSession, Stage

from .models import SessionScenario, ShadowDecision

KIND = "shadow"
RUN_AMOUNT = Decimal("1500000")
RUN_SIGNALS = {"on_call": False, "screen_share": False, "session_seconds": 80}
_forced: ContextVar[bool] = ContextVar("sabyr_shadow_forced", default=False)


def applies(client: Client) -> bool:
    if _forced.get():
        return True
    row = (SessionScenario.objects.select_related("session__stage")
           .filter(session__client=client, kind=KIND).first())
    # как и «Фейковый магазин», режим действует только для сессии «на экране»: сняли с экрана — защита вернулась
    return row is not None and row.session.stage.pinned_id == row.session_id


def intercept(client: Client, result) -> dict | None:
    """Вызывается из проверки перевода после оценки риска. Возвращает решение, которое было бы показано,
    и переводит результат в «без вопросов» — клиент в теневом режиме ничего не видит."""
    if result.level == "low" or not applies(client):
        return None
    decision = {"score": result.score, "level": result.level, "scheme": result.scheme,
                "sender_score": result.sender_score, "recipient_score": result.recipient_score,
                "reasons": [{"code": r["code"], "ru": r["ru"], "kz": r["kz"],
                             **({"rule": True} if r.get("rule") else {})} for r in result.reasons]}
    # клиент не должен увидеть ничего: ни уровня, ни балла, ни причин (история, зеркало на проекторе).
    # Настоящая оценка остаётся только в журнале теневого режима
    result.level = "low"
    result.score = 0
    result.sender_score = result.recipient_score = result.model_score = 0
    result.reasons = []
    result.rules = []
    return decision


def record(transfer: Transfer, decision: dict) -> None:
    ShadowDecision.objects.create(transfer=transfer, score=decision["score"], level=decision["level"],
                                  scheme=decision["scheme"] or "", detail=decision)


def set_mode(stage: Stage, on: bool) -> DemoSession:
    from stage import services as stage_services

    session = stage_services.pinned_session(stage)
    if on:
        other = SessionScenario.objects.filter(session=session).exclude(kind=KIND).first()
        if other:
            # у сессии один сценарий: молча затереть «Фейковый магазин» нельзя — ведущий этого не заметит
            raise InterventionError("scenario_active", "Сначала выключите сценарий «Фейковый магазин»", status=409)
        SessionScenario.objects.update_or_create(session=session, defaults={"kind": KIND})
    else:
        SessionScenario.objects.filter(session=session, kind=KIND).delete()
    stage_id = stage.id
    transaction.on_commit(lambda: stage_services.broadcast_stage(stage_id))
    return session


def run(stage: Stage) -> Transfer:
    """Теневой прогон: перевод героини на счёт мошенника сессии, проведённый в теневом режиме."""
    from intervention import services as intervention
    from stage import services as stage_services

    session = stage_services.pinned_session(stage)
    token = _forced.set(True)
    try:
        transfer, _ = intervention.check_transfer(session.client, session.scam_account.number, RUN_AMOUNT,
                                                  dict(RUN_SIGNALS))
    finally:
        _forced.reset(token)
    stage_services.broadcast_stage(stage.id)
    return transfer


def clear() -> None:
    SessionScenario.objects.filter(kind=KIND).delete()


def stage_view(stage: Stage) -> dict:
    on = bool(stage.pinned_id) and SessionScenario.objects.filter(session_id=stage.pinned_id, kind=KIND).exists()
    return {"on": on, "decisions": _rows(stage).count()}


def _rows(stage: Stage):
    clients = list(stage.sessions.values_list("client_id", flat=True))
    return (ShadowDecision.objects.filter(transfer__sender_account__owner__in=clients)
            .select_related("transfer__sender_account__owner", "transfer__sender_account__bank",
                            "transfer__recipient_account").order_by("-id"))


def cabinet(stage: Stage, lang: str = "ru") -> dict:
    """Журнал теневого режима для кабинета банка: только настоящие решения по переводам сессий этой сцены."""
    from stage.bank import _mask, _short_name

    rows = list(_rows(stage)[:30])
    pinned = stage.pinned_id
    out = []
    for d in rows:
        t = d.transfer
        out.append({
            "id": str(t.id), "at": t.created_at.isoformat(),
            "client": _short_name(t.sender_account.owner.full_name), "bank": t.sender_account.bank.name,
            "recipient": _mask(t.recipient_account.number), "amount": str(t.amount),
            "would": "pause" if d.level == "high" else "warn", "score": d.score,
            "scheme": scheme_info(d.scheme, lang)["title"],
            "reasons": [{"code": r["code"], "text": r[lang], **({"rule": True} if r.get("rule") else {})}
                        for r in d.detail.get("reasons", [])],
            # что произошло на самом деле: клиент ничего не увидел, перевод оформлен как обычный
            "status": t.status,
        })
    would_pause = [r for r in out if r["would"] == "pause"]
    return {"on": bool(pinned) and SessionScenario.objects.filter(session_id=pinned, kind=KIND).exists(),
            "decisions": out,
            "summary": {"total": len(out), "would_pause": len(would_pause),
                        "would_warn": len(out) - len(would_pause),
                        "sum": str(sum((Decimal(r["amount"]) for r in would_pause), Decimal("0")))}}
