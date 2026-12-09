"""E7. «Сейф» (флаг safe): сумма, которую клиент сам запретил переводить без паузы 24 часа и доверенного лица.

Клиент в спокойную минуту говорит банку: «вот эти деньги — неприкосновенные». Перевод, после которого на счёте
осталось бы меньше сейфа, всегда уходит на паузу — что бы ни посчитала модель и что бы ни говорил звонящий.
Пауза по сейфу — сутки (у обычной — `SABYR_COOLDOWN_MINUTES`), доверенное лицо спрашивается как при любой паузе.

Это правило, а не модель: в причине стоит `rule: True`, в `features._rules` перевода — код `SAFE`.

Уменьшить или убрать сейф можно только через 24 часа (как смену доверенного лица): иначе мошенник просто
продиктует «обнулите сейф». Увеличить — сразу.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from bank.models import Account, Client
from intervention.services import InterventionError

from .models import Safe

SAFE = "SAFE"
PAUSE_FLOOR = 75          # не ниже паузы (порог паузы — риск выше 70)
PAUSE_HOURS = 24
CHANGE_HOURS = 24


def _money(amount) -> str:
    return f"{int(amount):,}".replace(",", " ")


def _effective(client: Client) -> Safe | None:
    """Действующий сейф; отложенное уменьшение применяется, когда наступил срок."""
    safe = Safe.objects.filter(client=client).first()
    if safe is None or safe.pending_at is None or timezone.now() < safe.pending_at:
        return safe
    if safe.pending_amount == 0:
        safe.delete()
        return None
    safe.amount, safe.pending_amount, safe.pending_at = safe.pending_amount, None, None
    safe.save()
    return safe


def view(client: Client) -> dict:
    safe = _effective(client)
    account = client.main_account
    pending = None
    if safe and safe.pending_at:
        pending = {"amount": str(safe.pending_amount), "effective_at": safe.pending_at.isoformat()}
    return {"amount": str(safe.amount) if safe else None, "pending": pending,
            "balance": str(account.balance) if account else None,
            "pause_hours": PAUSE_HOURS, "change_hours": CHANGE_HOURS}


@transaction.atomic
def set_amount(client: Client, amount: Decimal) -> dict:
    """Задать сейф. Больше прежнего или первый раз — сразу; меньше или ноль — через CHANGE_HOURS часов."""
    if amount < 0 or amount != amount.to_integral_value():
        raise InterventionError("bad_amount", "Сумма сейфа — целое число тенге, не меньше нуля", status=400)
    account = client.main_account
    if account is None or amount > account.balance:
        raise InterventionError("above_balance", "Сейф не может быть больше денег на счёте", status=400)
    safe = _effective(client)
    if safe is None:
        if amount > 0:
            Safe.objects.create(client=client, amount=amount)
    elif amount >= safe.amount:
        safe.amount, safe.pending_amount, safe.pending_at = amount, None, None
        safe.save()
    else:
        safe.pending_amount = amount
        safe.pending_at = timezone.now() + timedelta(hours=CHANGE_HOURS)
        safe.save()
    return view(client)


def cancel_change(client: Client) -> dict:
    Safe.objects.filter(client=client).update(pending_amount=None, pending_at=None)
    return view(client)


def reason(amount) -> dict:
    return {
        "code": SAFE, "weight": None, "rule": True,
        "ru": f"Перевод затрагивает ваш сейф: {_money(amount)} ₸ вы сами запретили переводить без паузы и доверенного лица",
        "kz": f"Аударым сейфіңізге тиеді: {_money(amount)} ₸ соманы үзіліссіз және сенімді тұлғасыз аударуға өзіңіз тыйым салғансыз",
    }


def apply(result, client: Client, sender: Account, amount: Decimal) -> bool:
    """Правило сейфа для результата оценки (меняет его на месте). True — перевод затрагивает сейф."""
    safe = _effective(client)
    if safe is None or sender.balance - amount >= safe.amount:
        return False
    result.score = max(result.score, PAUSE_FLOOR)
    result.rules.append(SAFE)
    rest = [r for r in result.reasons if r["code"] != SAFE]
    head = [r for r in rest if r["code"] == "LEDGER_FLAG"]
    tail = [r for r in rest if r["code"] != "LEDGER_FLAG"]
    result.reasons = (head + [reason(safe.amount)] + tail)[:3]
    return True


def pause_until(now):
    """До какого времени стоит перевод, затронувший сейф."""
    return now + timedelta(hours=PAUSE_HOURS)
