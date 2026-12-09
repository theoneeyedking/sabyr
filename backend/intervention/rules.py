"""Явные правила поверх моделей риска. Правило — не модель: оно не обучалось, задано руками и подписано
(в причине стоит `rule: True`, в `features._rules` перевода — код правила). Каждое включается своим флагом.

RECENT_CALL — «трубку положили». Блокировка перевода во время звонка обходится просто: мошенник просит положить
трубку, перевести деньги и обещает перезвонить. Звонка в момент перевода уже нет, и признак `s_on_call` молчит.
Признака «недавний звонок» в моделях нет (и переобучать их перед финалом нельзя), поэтому это правило:
звонок закончился не больше RECENT_CALL_MINUTES минут назад и получатель новый — причина встаёт первой,
а риск не ниже предупреждения; если к тому же сумма нетипична или сам счёт получателя выглядит рискованно —
не ниже паузы.
"""
from __future__ import annotations

import math

from django.conf import settings

RECENT_CALL = "RECENT_CALL"
RECENT_CALL_WARN_FLOOR = 45     # новый получатель сразу после звонка — как минимум предупреждение
RECENT_CALL_PAUSE_FLOOR = 75    # плюс нетипичная сумма или рискованный счёт получателя — пауза
ATYPICAL_RATIO = 5              # тот же порог, что у причины AMOUNT_ATYPICAL
RISKY_RECIPIENT_SCORE = 40


def recent_call_reason(seconds: float) -> dict:
    minutes = max(1, round(seconds / 60))
    return {
        "code": RECENT_CALL, "weight": None, "rule": True,
        "ru": f"Вы начали перевод через {minutes} мин после телефонного разговора, а получатель для вас новый",
        "kz": f"Телефонмен сөйлескеннен кейін {minutes} минут өткенде аударым жасап жатырсыз, ал алушы сіз үшін жаңа",
    }


def apply_recent_call(result, feats: dict, signals: dict) -> bool:
    """Применяет правило к результату оценки (меняет его на месте). True — правило сработало."""
    seconds = signals.get("recent_call_seconds")
    if seconds is None or signals.get("on_call"):
        return False   # звонок идёт прямо сейчас — это уже видит модель (ON_CALL) и блокировка подтверждения
    if not isinstance(seconds, (int, float)) or not math.isfinite(seconds):
        return False
    if seconds < 0 or seconds > settings.SABYR["RECENT_CALL_MINUTES"] * 60:
        return False
    if feats.get("s_new_recipient") != 1:
        return False   # знакомому получателю после разговора переводят постоянно — не шумим
    ratio = feats.get("s_amount_ratio")
    atypical = ratio is not None and ratio == ratio and ratio >= ATYPICAL_RATIO
    floor = (RECENT_CALL_PAUSE_FLOOR if atypical or result.recipient_score >= RISKY_RECIPIENT_SCORE
             else RECENT_CALL_WARN_FLOOR)
    result.score = max(result.score, floor)
    result.rules.append(RECENT_CALL)
    # причина правила — первой, но после отметки реестра (она всегда главная); всего по-прежнему не больше трёх
    rest = [r for r in result.reasons if r["code"] != RECENT_CALL]
    head = [r for r in rest if r["code"] == "LEDGER_FLAG"]
    tail = [r for r in rest if r["code"] != "LEDGER_FLAG"]
    result.reasons = (head + [recent_call_reason(seconds)] + tail)[:3]
    return True
