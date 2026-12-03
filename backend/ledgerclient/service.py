"""Работа backend с межбанковским реестром: чтение отметок, запись предупреждений и отметок."""
from __future__ import annotations

import logging
import threading
import time

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from bank.models import Account, Bank, Transfer

from . import hashing
from .client import LedgerUnavailable, get_ledger
from .models import KnownFlag, LedgerOutbox, WarningEvidence

log = logging.getLogger(__name__)

# Ответы клиента, которые фиксируются в реестре
SHOWN = "WARNING_SHOWN"
CONFIRMED = "CONFIRMED_AFTER_WARNING"
CANCELLED = "CANCELLED_BY_CLIENT"
TRUSTED_DECLINED = "DECLINED_BY_TRUSTED_PERSON"
TRUSTED_APPROVED = "APPROVED_BY_TRUSTED_PERSON"
REPORTED = "REPORTED_AS_FRAUD_BY_CLIENT"
TRUSTED_NO_ANSWER = "NO_ANSWER_FROM_TRUSTED_PERSON"


def _mark_drop(account: Account) -> None:
    from risk.services import mark_drop  # импорт здесь: risk сам использует ledgerclient

    mark_drop(account)


def lookup_flags(bank_id: str, account: Account) -> dict:
    """Отметки по счёту из реестра. Никогда не бросает исключение: недоступность реестра не должна
    ломать перевод, но статус честно возвращается вызывающему (ok / unavailable / disabled)."""
    acc_hash = hashing.account_hash(account.number)
    ledger = get_ledger()
    if ledger is None:
        return {"status": "disabled", "account_hash": acc_hash, "flags": []}
    try:
        flags = ledger.get_account_flags(bank_id, acc_hash)
    except LedgerUnavailable as e:
        log.warning("реестр недоступен: %s", e)
        cached = [{"reason": f.reason, "bankId": f.bank_id_code, "timestamp": f.flagged_at.isoformat(), "cached": True}
                  for f in KnownFlag.objects.filter(account_hash=acc_hash)]
        return {"status": "unavailable", "account_hash": acc_hash, "flags": cached}
    bank_names = dict(Bank.objects.values_list("msp_id", "name"))
    for f in flags:
        f["bank_name"] = bank_names.get(f.get("bankId", ""), f.get("bankId", ""))  # «Банк А» вместо Org1MSP
        _, created = KnownFlag.objects.update_or_create(
            account_hash=acc_hash, bank_id_code=f.get("bankId", ""), reason=f.get("reason", ""),
            defaults={"account": account, "flagged_at": parse_datetime(f.get("timestamp", "")) or timezone.now()})
        if created:
            _mark_drop(account)   # новая отметка из реестра: соседи счёта по переводам сразу становятся «близкими к дропу»
    return {"status": "ok", "account_hash": acc_hash, "flags": flags}


def _enqueue(kind: str, bank_id: str, payload: dict) -> LedgerOutbox:
    row = LedgerOutbox.objects.create(kind=kind, bank_id=bank_id, payload=payload)
    if settings.LEDGER_SYNC:
        process_outbox_row(row.id)
    else:
        transaction.on_commit(_kick_drainer)
    return row


# В каждом процессе очередь разбирает не больше одного фонового потока. Раньше поток запускался на каждую
# запись: при наплыве зала десятки потоков держали по соединению с БД и упирались в max_connections.
_drainer_lock = threading.Lock()
_drain_wanted = threading.Event()


def _kick_drainer() -> None:
    _drain_wanted.set()
    if _drainer_lock.acquire(blocking=False):
        threading.Thread(target=_drain_in_thread, daemon=True).start()   # поток сам отпустит блокировку


def kick_outbox() -> None:
    """Запускает разбор очереди, если в ней что-то есть (например, записи, оставшиеся со времени сбоя реестра)."""
    if settings.LEDGER_SYNC:
        drain_outbox()
    elif LedgerOutbox.objects.filter(status=LedgerOutbox.Status.PENDING).exists():
        _kick_drainer()


def _drain_in_thread() -> None:
    held = True   # блокировку взял _kick_drainer для этого потока
    try:
        while True:
            _drain_wanted.clear()
            for _ in range(30):  # если очередь занята другим процессом, дожидаемся и проверяем, что ничего не осталось
                drain_outbox(retries=6)
                if not LedgerOutbox.objects.filter(status=LedgerOutbox.Status.PENDING).exists():
                    break
                time.sleep(1)
            held = False
            _drainer_lock.release()
            # запись, поставленная, пока поток заканчивал работу, не должна остаться без разбора
            if not _drain_wanted.is_set() or not _drainer_lock.acquire(blocking=False):
                return
            held = True
    except Exception:  # фоновый поток не должен падать молча
        log.exception("ошибка отправки очереди в реестр")
    finally:
        if held:
            _drainer_lock.release()
        connection.close()   # поток одноразовый: соединение не должно висеть до conn_max_age


def process_outbox_row(row_id: int) -> bool:
    """Отправляет одну запись в реестр. Возвращает True, если запись больше не требует отправки."""
    row = LedgerOutbox.objects.get(id=row_id)
    if row.status != LedgerOutbox.Status.PENDING:
        return True
    ledger = get_ledger()
    if ledger is None:
        row.error = "реестр не настроен (LEDGER_GATEWAY_URL пуст)"
        row.save(update_fields=["error"])
        return False
    row.attempts += 1
    try:
        if row.kind == "record_warning":
            res = ledger.record_warning(row.bank_id, **row.payload)
        elif row.kind == "flag_account":
            res = ledger.flag_account(row.bank_id, **row.payload)
        else:
            raise ValueError(row.kind)
        row.status, row.tx_id, row.error = LedgerOutbox.Status.DONE, (res or {}).get("txId", ""), ""
    except LedgerUnavailable as e:
        row.error = str(e)
        log.warning("запись в реестр не удалась (попытка %s): %s", row.attempts, e)
        if row.attempts >= 20:
            row.status = LedgerOutbox.Status.FAILED
    # только свои поля: priority мог поднять сигнал сцены, пока запись отправлялась
    row.save(update_fields=["status", "tx_id", "error", "attempts"])
    return row.status != LedgerOutbox.Status.PENDING


_OUTBOX_LOCK_KEY = 0x5AB1E0  # advisory-блокировка PostgreSQL: очередь разбирает один процесс


def drain_outbox(retries: int = 1) -> int:
    """Отправляет накопившиеся записи строго по порядку создания.

    Порядок важен: записи одного перевода меняют один ключ реестра, и параллельные транзакции
    Fabric отклонил бы по MVCC-конфликту. Поэтому очередь разбирается последовательно, каждая
    запись ждёт подтверждения блока, а при ошибке разбор останавливается и повторяется позже.
    Записи с приоритетом идут вперёд; внутри одного приоритета — по порядку создания.
    """
    with connection.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", [_OUTBOX_LOCK_KEY])
        if not cur.fetchone()[0]:
            return 0  # очередь уже разбирает другой поток или процесс
    sent = 0
    try:
        for attempt in range(retries):
            failed = False
            while True:
                # следующую запись выбираем заново после каждой отправки: приоритетная запись, появившаяся
                # во время разбора длинной очереди, уходит сразу после текущей, а не в конце
                row_id = (LedgerOutbox.objects.filter(status=LedgerOutbox.Status.PENDING)
                          .order_by("-priority", "id").values_list("id", flat=True).first())
                if row_id is None:
                    break
                if not process_outbox_row(row_id):
                    failed = True
                    break
                sent += 1
            if not failed:
                break
            if attempt + 1 < retries:
                time.sleep(min(2 ** attempt, 15))
    finally:
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_unlock(%s)", [_OUTBOX_LOCK_KEY])
    return sent


def flush_outbox() -> int:
    """Повторная отправка накопившихся записей (команда `flush_ledger_outbox`, можно ставить в cron)."""
    return drain_outbox(retries=1)


def record_warning(transfer: Transfer, response: str, warning: dict | None = None) -> WarningEvidence:
    """Фиксирует в реестре: какое предупреждение показали клиенту и что он ответил."""
    t_hash = hashing.transfer_hash(transfer.id)
    evidence = WarningEvidence.objects.filter(transfer=transfer).first()
    if evidence is None:
        warning = warning or {}
        evidence = WarningEvidence.objects.create(
            transfer=transfer, transfer_hash=t_hash, warning=warning,
            warning_hash=hashing.payload_hash("warning", warning))
    ts = timezone.now().isoformat(timespec="seconds")
    response_payload = {"response": response, "timestamp": ts}
    response_hash = hashing.payload_hash("response", response_payload)
    evidence.responses = evidence.responses + [dict(response_payload, response_hash=response_hash)]
    evidence.save(update_fields=["responses"])
    _enqueue("record_warning", transfer.sender_account.bank_id, {
        "transfer_hash": t_hash, "warning_hash": evidence.warning_hash,
        "response_hash": response_hash, "timestamp": ts})
    return evidence


def flag_account(transfer: Transfer, reason: str) -> None:
    """Помечает счёт получателя как дроп от имени банка отправителя."""
    account = transfer.recipient_account
    acc_hash = hashing.account_hash(account.number)
    bank_id = transfer.sender_account.bank_id
    KnownFlag.objects.update_or_create(
        account_hash=acc_hash, bank_id_code=bank_id, reason=reason,
        defaults={"account": account, "flagged_at": timezone.now()})
    _mark_drop(account)
    _enqueue("flag_account", bank_id, {"account_hash": acc_hash, "reason": reason})
