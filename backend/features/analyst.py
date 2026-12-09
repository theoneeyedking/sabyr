"""E8 и E9 — инструменты антифрод-отдела в кабинете банка.

E8. Сводка схем (флаг scheme_summary): по обезличенным событиям стенда — какие схемы встречались, чем
закончились переводы и что клиенты отвечали помощнику. В сводке нет имён и номеров счетов; реплики клиентов
проходят ту же очистку, что и перед отправкой в языковую модель (`assistant.guard.redact`).

E9. Кнопки аналитика (флаг analyst_labels): «подтверждено» или «ложное срабатывание» у перевода, на котором
Sabyr вмешался. Метка сохраняется (`AnalystLabel`) — это размеченные примеры для дообучения модели и честный
счётчик ложных срабатываний. На стенде метку ставит ведущий; в банке — сотрудник антифрод-отдела.

Обе функции читают только переводы демо-сессий этой сцены, сделанные после входа по QR.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from decimal import Decimal

from django.db.models import Q

from assistant import guard
from bank.models import Transfer
from intervention.schemes import scheme_info
from intervention.services import InterventionError
from stage.models import Stage
from trusted import contacts

from .models import AnalystLabel

_DIGITS = re.compile(r"\d{3,}")   # коды из SMS, CVV, суммы — на проектор цифры из реплик не выводим

CONFIRMED, FALSE_POSITIVE = "confirmed", "false_positive"
LABELS = (CONFIRMED, FALSE_POSITIVE)

# быстрые ответы из приложения (кнопки под вопросом помощника) — на обоих языках
_QUICK = {"да": "yes", "иә": "yes", "нет": "no", "жоқ": "no",
          "не уверен(а)": "unsure", "не уверен": "unsure", "не уверена": "unsure", "сенімді емеспін": "unsure"}
_OUTCOME = {Transfer.Status.CANCELLED: "cancelled", Transfer.Status.DECLINED: "declined",
            Transfer.Status.CONFIRMED: "confirmed"}


def _transfers(stage: Stage):
    """Переводы сцены, на которых Sabyr вмешался (предупреждение или пауза), сделанные после входа по QR."""
    out = []
    for s in stage.sessions.all():
        qs = (Transfer.objects.filter(created_at__gte=s.created_at).exclude(risk_level="low")
              .filter(Q(sender_account__owner=s.client_id) | Q(recipient_account=s.scam_account_id))
              .select_related("sender_account__owner", "recipient_account__owner")
              .prefetch_related("assistant_messages"))
        out.extend(qs)
    seen, unique = set(), []
    for t in sorted(out, key=lambda t: t.created_at, reverse=True):
        if t.id not in seen:
            seen.add(t.id)
            unique.append(t)
    return unique


# ------------------------------------------------------------------------------------------------- E9. метки
def set_label(stage: Stage, transfer_id, label: str | None) -> dict:
    """Поставить, сменить или снять (label=None) метку аналитика у перевода этой сцены."""
    if label is not None and label not in LABELS:
        raise InterventionError("bad_label", "Метка: confirmed, false_positive или null", status=400)
    transfer = next((t for t in _transfers(stage) if str(t.id) == str(transfer_id)), None)
    if transfer is None:
        raise InterventionError("transfer_not_found", "Перевод не найден среди событий стенда", status=404)
    if label is None:
        AnalystLabel.objects.filter(transfer=transfer).delete()
    else:
        AnalystLabel.objects.update_or_create(transfer=transfer, defaults={"label": label})
    return labels(stage)


def labels(stage: Stage) -> dict:
    transfers = _transfers(stage)
    marks = dict(AnalystLabel.objects.filter(transfer__in=transfers).values_list("transfer_id", "label"))
    confirmed = sum(1 for v in marks.values() if v == CONFIRMED)
    false = sum(1 for v in marks.values() if v == FALSE_POSITIVE)
    return {"marks": {str(k): v for k, v in marks.items()},
            "summary": {"confirmed": confirmed, "false_positive": false, "unlabeled": len(transfers) - len(marks),
                        # доля подтверждённых среди размеченных: то, что банк назовёт точностью срабатываний
                        "precision": round(100 * confirmed / (confirmed + false)) if confirmed + false else None}}


# ------------------------------------------------------------------------------------------------- E8. сводка
def _answer_kind(text: str) -> str:
    return _QUICK.get(text.strip().lower().rstrip(".!"), "other")


def summary(stage: Stage, lang: str = "ru") -> dict:
    transfers = _transfers(stage)
    marks = dict(AnalystLabel.objects.filter(transfer__in=transfers).values_list("transfer_id", "label"))
    groups: dict[str, list[Transfer]] = defaultdict(list)
    for t in transfers:
        groups[t.scheme or "unknown"].append(t)

    schemes = []
    for code, items in sorted(groups.items(), key=lambda kv: len(kv[1]), reverse=True):
        outcomes = Counter(_OUTCOME.get(t.status, "pending") for t in items)
        reasons = Counter()
        sample: dict[str, str] = {}
        answers = Counter()
        said: list[str] = []
        for t in items:
            for r in t.reasons:
                reasons[r["code"]] += 1
                sample.setdefault(r["code"], r.get(lang) or r.get("ru", ""))
            contact = contacts.active_contact(t.sender_account.owner)
            names = tuple(n for n in (t.sender_account.owner.full_name, t.recipient_account.display_name,
                                      t.recipient_account.owner.full_name if t.recipient_account.owner_id else "",
                                      contact.trusted.full_name if contact else "") if n)
            for m in t.assistant_messages.all():
                if m.role != "user":
                    continue
                kind = _answer_kind(m.text)
                answers[kind] += 1
                if kind == "other" and len(said) < 4:
                    said.append(_DIGITS.sub("•••", guard.redact(m.text, names))[:140])
        stopped = [t for t in items if t.status in (Transfer.Status.CANCELLED, Transfer.Status.DECLINED)]
        schemes.append({
            "code": code, "title": scheme_info(code, lang)["title"], "count": len(items),
            "paused": sum(1 for t in items if t.risk_level == "high"),
            "sum": str(sum((t.amount for t in items), Decimal("0"))),
            "stopped_sum": str(sum((t.amount for t in stopped), Decimal("0"))),
            "outcomes": {k: outcomes.get(k, 0) for k in ("cancelled", "declined", "confirmed", "pending")},
            "reasons": [{"code": c, "count": n, "text": sample[c]} for c, n in reasons.most_common(4)],
            "answers": {k: answers.get(k, 0) for k in ("yes", "no", "unsure", "other")},
            "said": said,
            "labels": {"confirmed": sum(1 for t in items if marks.get(t.id) == CONFIRMED),
                       "false_positive": sum(1 for t in items if marks.get(t.id) == FALSE_POSITIVE)},
        })
    return {"total": len(transfers), "schemes": schemes}
