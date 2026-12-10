"""Повтор запроса проверки перевода (флаг auto_retry).

Ответ на проверку может потеряться в сети уже после того, как сервер создал перевод. Приложение повторяет
запрос само и шлёт тот же заголовок `Idempotency-Key`. По ключу сервер отдаёт уже созданный перевод, а не
создаёт второй: один перевод, одна пауза, одна запись в журнале.

Ключ действует в пределах одного клиента. Пока первый запрос ещё выполняется (ждёт языковую модель), повтор
ждёт его на блокировке и получает тот же перевод. Без флага заголовок не читается вовсе.
"""
from __future__ import annotations

import hashlib
import re
import time
from contextlib import contextmanager

from django.db import connection

from bank.models import Client, Transfer
from flags import services as flags

from .models import CheckKey

HEADER = "Idempotency-Key"
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
LOCK_WAIT_SECONDS = 25   # дольше проверка не идёт: у приложения таймаут запроса 20 с


def _error(code: str, message: str, status: int):
    from intervention.services import InterventionError   # intervention сам читает features — импорт здесь, без цикла

    return InterventionError(code, message, status=status)


def key_from(request) -> str | None:
    """Ключ повтора из запроса; None — флаг выключен или приложение ключ не прислало."""
    if not flags.enabled("auto_retry"):
        return None
    raw = (request.headers.get(HEADER) or "").strip()
    if not raw:
        return None
    if not KEY_RE.match(raw):
        raise _error("idempotency_key_invalid", "Неверный ключ повтора запроса", 400)
    return raw


def _lock_id(client: Client, key: str) -> int:
    digest = hashlib.sha256(f"check:{client.id}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


@contextmanager
def locked(client: Client, key: str):
    """Запросы одного клиента с одним ключом идут по очереди.

    Блокировка — на соединение, не на транзакцию: проверка ждёт языковую модель вне транзакции, и держать
    ради ключа открытую транзакцию нельзя. Оборвался процесс — PostgreSQL снимает блокировку сам.
    """
    lock = _lock_id(client, key)
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        with connection.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", [lock])
            got = cur.fetchone()[0]
        if got:
            break
        if time.monotonic() >= deadline:
            raise _error("check_in_progress", "Проверка этого перевода ещё идёт. Подождите немного", 409)
        time.sleep(0.2)
    try:
        yield
    finally:
        try:
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", [lock])
        except Exception:
            # снять не удалось (соединение или транзакция сломаны) — закрываем соединение: блокировка уйдёт с ним
            connection.close()


def find(client: Client, key: str) -> Transfer | None:
    """Перевод, уже созданный по этому ключу."""
    rec = CheckKey.objects.filter(client=client, key=key).first()
    if rec is None:
        return None
    transfer = Transfer.objects.filter(id=rec.transfer_id).first()
    if transfer is None:
        rec.delete()   # перевод удалён прежней версией кода, строка осиротела — ключ свободен
    return transfer


def must_match(transfer: Transfer, recipient_id: int | None, amount) -> None:
    """Тот же ключ — только для того же перевода: другой получатель или сумма по старому ключу не проходят."""
    if recipient_id != transfer.recipient_account_id or amount != transfer.amount:
        raise _error("idempotency_key_reused", "Ключ повтора уже использован для другого перевода", 409)


def remember(client: Client, key: str, transfer: Transfer) -> None:
    """Запомнить ключ. Вызывается в той же транзакции, что создаёт перевод: либо есть оба, либо ни одного."""
    CheckKey.objects.create(client=client, key=key, transfer=transfer)
