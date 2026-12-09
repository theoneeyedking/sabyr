"""Проверка готовности стенда перед показом: что работает, что нет и что из этого следует на сцене.

Запросов к LLM здесь нет (кроме явной пробы probe_llm): лимит ключа маленький, а готовность нужно
проверять часто. Каждая проверка возвращает status: ok — работает, warn — показ пройдёт с оговоркой,
fail — показывать нельзя.
"""
from __future__ import annotations

import logging
import time
import uuid

from asgiref.sync import async_to_sync
from django.conf import settings
from django.utils import timezone

from assistant.models import LLMUsage
from assistant.providers import LLMUnavailable, get_provider
from bank.demo import AIDOS_ACCOUNT, DANIYAR_ACCOUNT, DROP_ACCOUNT, DROP_AGE_DAYS, GULNARA_ACCOUNT
from bank.models import Account, Transfer
from ledgerclient import hashing
from ledgerclient import service as ledger_service
from ledgerclient.client import LedgerUnavailable, get_ledger
from ledgerclient.models import LedgerOutbox
from risk.models import RecipientPassport

from .models import DemoSession, Stage

log = logging.getLogger(__name__)

OK, WARN, FAIL = "ok", "warn", "fail"


def _item(check_id: str, title: str, status: str, detail: str, **extra) -> dict:
    return {"id": check_id, "title": title, "status": status, "detail": detail, **extra}


def _seed() -> dict:
    numbers = [GULNARA_ACCOUNT, DANIYAR_ACCOUNT, DROP_ACCOUNT, AIDOS_ACCOUNT]
    found = {a.number: a for a in Account.objects.filter(number__in=numbers)}
    missing = [n for n in numbers if n not in found]
    if missing:
        return _item("seed", "Демо-данные", FAIL, "Нет героев сценария — выполните make seed")
    if not RecipientPassport.objects.filter(account=found[DROP_ACCOUNT]).exists():
        return _item("seed", "Демо-данные", FAIL, "Нет паспорта счёта мошенника — выполните make seed")
    age = (timezone.now() - found[DROP_ACCOUNT].opened_at).days - DROP_AGE_DAYS
    transfers = Transfer.objects.count()
    return _item("seed", "Демо-данные", OK, f"Герои на месте, переводов в истории: {transfers}, "
                                            f"данные залиты {max(age, 0)} дн. назад", seeded_days_ago=max(age, 0))


def _redis() -> dict:
    title = "Redis и рассылка событий"
    if not settings.CHANNEL_LAYERS:
        return _item("redis", title, WARN, "REDIS_URL не задан: пульт и телефоны обновляются опросом раз в 2–3 с")
    try:
        from channels.layers import get_channel_layer

        layer = get_channel_layer()
        token = uuid.uuid4().hex

        async def roundtrip():
            import asyncio

            channel = await layer.new_channel("health")
            await layer.send(channel, {"type": "ping", "token": token})
            return await asyncio.wait_for(layer.receive(channel), 2)

        started = time.monotonic()
        got = async_to_sync(roundtrip)()
        ms = round((time.monotonic() - started) * 1000)
        if got.get("token") != token:
            return _item("redis", title, FAIL, "Сообщение вернулось искажённым")
        return _item("redis", title, OK, f"Сообщение прошло туда и обратно за {ms} мс", ms=ms)
    except Exception as e:  # noqa: BLE001 — проверка готовности не должна падать сама
        return _item("redis", title, WARN, f"Redis недоступен ({type(e).__name__}): пульт и телефоны перейдут на опрос")


def _ledger() -> dict:
    title = "Межбанковский реестр (Fabric)"
    ledger = get_ledger()
    if ledger is None:
        return _item("ledger", title, WARN, "LEDGER_GATEWAY_URL пуст — реестр выключен, второй акт показать нельзя")
    started = time.monotonic()
    try:
        # чтение от имени обоих банков: проверяет шлюз, пиры обеих организаций и чейнкод
        for bank in ("A", "B"):
            ledger.get_account_flags(bank, hashing.account_hash(DROP_ACCOUNT))
    except LedgerUnavailable as e:
        return _item("ledger", title, FAIL, f"Реестр не отвечает: {str(e)[:160]}. После перезагрузки — make demo-start")
    ms = round((time.monotonic() - started) * 1000)
    pending = LedgerOutbox.objects.filter(status=LedgerOutbox.Status.PENDING).count()
    failed = LedgerOutbox.objects.filter(status=LedgerOutbox.Status.FAILED).count()
    if pending and not failed:
        # реестр отвечает, а записи висят — например, остались со времени сбоя: запускаем разбор сразу
        ledger_service.kick_outbox()
        return _item("ledger", title, WARN, f"Читается за {ms} мс; в очереди записей: {pending} — разбор запущен, "
                                            f"около 2 с на запись", ms=ms, pending=pending, failed=0)
    if pending or failed:
        return _item("ledger", title, WARN, f"Читается за {ms} мс, но в очереди записей: {pending}, не записано: "
                                            f"{failed} — выполните manage.py flush_ledger_outbox", ms=ms,
                     pending=pending, failed=failed)
    return _item("ledger", title, OK, f"Оба банка читают реестр, {ms} мс; очередь записей пуста", ms=ms,
                 pending=0, failed=0)


def llm_usage() -> dict:
    limit = settings.LLM_DAILY_LIMIT
    used = LLMUsage.objects.filter(day=timezone.localdate()).values_list("calls", flat=True).first() or 0
    return {"limit": limit, "used": used, "left": max(limit - used, 0) if limit > 0 else None}


def _llm() -> dict:
    title = "LLM (причины и помощник)"
    usage = llm_usage()
    model = settings.LLM_MODEL or "по умолчанию"
    if settings.LLM_PROVIDER in ("anthropic", "api") and not settings.LLM_API_KEY:
        return _item("llm", title, WARN, "LLM_API_KEY не задан: причины шаблонные, помощник отвечает заготовками", **usage)
    base = f"провайдер {settings.LLM_PROVIDER}, модель {model}"
    if usage["limit"] <= 0:
        # счётчик ведётся только при заданном лимите
        return _item("llm", title, OK, f"{base}; суточный лимит не задан", **usage)
    if usage["left"] == 0:
        return _item("llm", title, FAIL, f"{base}; суточный лимит {usage['limit']} исчерпан — увеличьте LLM_DAILY_LIMIT",
                     **usage)
    status = WARN if usage["left"] < 30 else OK   # один показ с диалогом — около 6 запросов
    return _item("llm", title, status, f"{base}; сегодня {usage['used']} из {usage['limit']}, осталось {usage['left']}",
                 **usage)


def _stage() -> dict:
    sessions = DemoSession.objects.count()
    policy = "LLM — только сессии на экране" if settings.STAGE_LLM_PINNED_ONLY else "LLM — всем сессиям"
    cooldown = settings.SABYR["COOLDOWN_MINUTES"]
    return _item("stage", "Сцена", OK, f"Сессий сейчас: {sessions}; {policy}; пауза {cooldown} мин, "
                                       f"ответ доверенного лица ждём {settings.SABYR['TRUSTED_WAIT_MINUTES']} мин",
                 sessions=sessions)


def report() -> dict:
    checks = [_item("backend", "Backend и база данных", OK, "Отвечает"), _seed(), _redis(), _ledger(), _llm(), _stage()]
    try:   # сторож туннеля и сервис речи; их сбой не должен ломать проверку готовности
        from features import health_extra

        stage = Stage.objects.order_by("id").first()
        checks += health_extra.checks((stage.public_url if stage else "") or settings.STAGE_PUBLIC_URL)
    except Exception:  # noqa: BLE001
        log.exception("дополнительные проверки готовности не выполнены")
    worst = FAIL if any(c["status"] == FAIL for c in checks) else WARN if any(c["status"] == WARN for c in checks) else OK
    return {"status": worst, "checked_at": timezone.now().isoformat(timespec="seconds"), "checks": checks}


def probe_llm() -> dict:
    """Один настоящий короткий запрос к LLM — только по явной кнопке: он расходует лимит ключа."""
    started = time.monotonic()
    try:
        provider = get_provider()
        text = provider.generate("Ответь одним словом: готов.", [{"role": "user", "content": "Проверка связи."}],
                                 max_tokens=200)
    except LLMUnavailable as e:
        return {"status": FAIL, "detail": str(e)[:300], **llm_usage()}
    except Exception as e:  # noqa: BLE001
        return {"status": FAIL, "detail": f"ошибка LLM: {type(e).__name__}", **llm_usage()}
    ms = round((time.monotonic() - started) * 1000)
    return {"status": OK, "detail": f"Ответ за {ms} мс: {text[:60]}", "ms": ms, "provider": provider.name, **llm_usage()}
