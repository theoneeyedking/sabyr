"""Дополнения к кабинету банка — каждое за своим флагом. В ответ `GET /api/stage/<код>/bank` попадают только
блоки включённых функций; с выключенными флагами ответ тот же, что в golden-1."""
from __future__ import annotations

from django.db.models import Q

from bank.models import Transfer
from flags import services as flags
from ledgerclient import hashing
from stage.models import Stage


def no_questions(stage: Stage) -> dict:
    """B5. «Прошло без вопросов, %»: доля переводов, которые Sabyr пропустил сразу, без предупреждения и паузы.

    Считаются все переводы, сделанные клиентами демо-сессий этой сцены после входа (на любые счета), а не только
    на счёт мошенника: цена защиты для банка — как раз то, скольким честным переводам она не помешала.
    """
    ids: set = set()
    passed: set = set()
    for s in stage.sessions.all():
        # переводы клиента сессии и переводы на её счёт мошенника (второй акт — клиент другого банка):
        # то же множество, что в счётчике «Проверено переводов», плюс обычные переводы
        mine = Transfer.objects.filter(created_at__gte=s.created_at).filter(
            Q(sender_account__owner=s.client_id) | Q(recipient_account=s.scam_account_id))
        for tid, level in mine.values_list("id", "risk_level"):
            ids.add(tid)
            if level == "low":
                passed.add(tid)
    checked = len(ids)
    return {"checked": checked, "passed": len(passed), "share": round(100 * len(passed) / checked) if checked else None}


def extras(stage: Stage, lang: str = "ru", accounts: list | None = None) -> dict:
    out = {}
    if flags.enabled("no_questions_rate"):
        out["no_questions"] = no_questions(stage)
    if flags.enabled("dispute_dossier"):
        out["dossier"] = True
    if flags.enabled("shadow_mode"):
        from . import shadow

        out["shadow"] = shadow.cabinet(stage, lang)
    if flags.enabled("scheme_summary"):
        from . import analyst

        out["schemes"] = analyst.summary(stage, lang)
    if flags.enabled("analyst_labels"):
        from . import analyst

        out["labels"] = analyst.labels(stage)
    if flags.enabled("bank_graph"):
        from . import graph

        out["graph"] = graph.cabinet(stage)
    if flags.enabled("recipient_guard"):
        from . import recipient_guard

        out["recipient_reports"] = recipient_guard.cabinet(stage)
    if flags.enabled("antifraud_adapter"):
        from . import antifraud

        out["antifraud"] = antifraud.summary(lang)
        # место под отметку центра — только у счетов, которые кабинет показывает (помеченных): о прочих
        # счетах центр не спрашиваем
        shown = {a["hash"] for a in accounts or []}
        numbers = {hashing.account_hash(n): n for n in stage.sessions.values_list("scam_account__number", flat=True)}
        out["account_marks"] = {h: antifraud.recipient_mark(n, lang) for h, n in numbers.items() if h in shown}
    return out
