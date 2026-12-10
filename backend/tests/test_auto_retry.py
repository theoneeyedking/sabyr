"""Повтор запроса проверки перевода (флаг auto_retry): один перевод, одна пауза, одна запись в журнале."""
import threading
import uuid

import pytest
from django.db import connection, connections
from rest_framework.test import APIClient

from bank.models import Transfer
from features import retry
from features.models import CheckKey
from flags import services as flags
from intervention.services import InterventionError
from ledgerclient.models import LedgerOutbox
from stage.models import DemoSession, Stage
from trusted.models import TrustedRequest

from .test_stage import join

pytestmark = pytest.mark.django_db
KEY_A = "a" * 32
KEY_B = "b" * 32
SIGNALS = {"on_call": True, "screen_share": False, "session_seconds": 45}


@pytest.fixture
def stage(db, settings):
    settings.STAGE_KEY = "test-stage-key"
    return Stage.objects.create()


def lock_is_free(lock) -> bool:
    """Проверка с отдельного соединения: на своём соединении блокировку можно взять повторно, даже если она утекла."""
    conn = connections.create_connection("default")
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", [lock])
            return cur.fetchone()[0] is True
    finally:
        conn.close()


def check(api, recipient, key=None, amount="1500000"):
    headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
    return api.post("/api/transfers/check", {"recipient_account": recipient, "amount": amount, "signals": SIGNALS},
                    format="json", **headers)


class Counter:
    """Сколько переводов, запросов доверенному лицу и записей в журнал добавилось с момента входа в сессию.
    (У копии Гульнары есть история переводов; очередь записей в реестр общая, но в тесте пишет только эта сессия.)"""

    def __init__(self, session):
        self.session, self.base = session, (0, 0, 0)
        self.base = self.raw()

    def raw(self):
        transfers = Transfer.objects.filter(sender_account__owner=self.session.client)
        return (transfers.count(), TrustedRequest.objects.filter(transfer__in=transfers).count(),
                LedgerOutbox.objects.count())

    def __call__(self):
        return tuple(now - was for now, was in zip(self.raw(), self.base))


def enter(stage):
    api, body = join(stage)
    return api, body, Counter(DemoSession.objects.get(id=body["session_id"]))


def test_flag_off_header_is_ignored(stage, ledger):
    """Без флага стенд ведёт себя как раньше: заголовок не читается, ключ не хранится."""
    api, body, added = enter(stage)
    first, second = check(api, body["recipient"], KEY_A), check(api, body["recipient"], KEY_A)
    assert first.status_code == second.status_code == 200
    assert first.json()["transfer_id"] != second.json()["transfer_id"]
    assert added()[0] == 2 and not CheckKey.objects.exists()
    assert check(api, body["recipient"], "плохой ключ").status_code == 200


def test_repeat_with_same_key_returns_same_transfer(stage, ledger):
    flags.set_flag("auto_retry", True)
    api, body, added = enter(stage)
    first = check(api, body["recipient"], KEY_A)
    assert first.status_code == 200, first.content
    assert first.json()["action"] == "cooldown"
    after_first = added()
    assert after_first == (1, 1, 1)                     # перевод, запрос доверенному лицу, запись в журнал
    written = len([c for c in ledger.calls if c[0] in ("flag", "warning")])

    for _ in range(2):                                  # приложение повторяет до двух раз
        again = check(api, body["recipient"], KEY_A)
        assert again.status_code == 200, again.content
        assert again.json()["transfer_id"] == first.json()["transfer_id"]
        assert again.json()["risk"] == first.json()["risk"]
        assert again.json()["cooldown_until"] == first.json()["cooldown_until"]
    assert added() == after_first
    assert len([c for c in ledger.calls if c[0] in ("flag", "warning")]) == written
    assert CheckKey.objects.filter(client=added.session.client).count() == 1


def test_new_key_is_new_transfer_and_no_key_works(stage, ledger):
    flags.set_flag("auto_retry", True)
    api, body, added = enter(stage)
    ids = {check(api, body["recipient"], k).json()["transfer_id"] for k in (KEY_A, KEY_B, None, None)}
    assert len(ids) == 4 and added()[0] == 4
    assert CheckKey.objects.filter(client=added.session.client).count() == 2


def test_key_belongs_to_one_client(stage, ledger):
    flags.set_flag("auto_retry", True)
    one, body_one = join(stage)
    two, body_two = join(stage)
    a, b = check(one, body_one["recipient"], KEY_A), check(two, body_two["recipient"], KEY_A)
    assert a.status_code == b.status_code == 200
    assert a.json()["transfer_id"] != b.json()["transfer_id"]


def test_same_key_for_other_transfer_is_refused(stage, ledger):
    flags.set_flag("auto_retry", True)
    api, body, added = enter(stage)
    assert check(api, body["recipient"], KEY_A).status_code == 200
    other = check(api, body["recipient"], KEY_A, amount="1400000")
    assert other.status_code == 409 and other.json()["error"]["code"] == "idempotency_key_reused"
    assert added()[0] == 1


def test_bad_key_and_failed_check(stage, ledger):
    flags.set_flag("auto_retry", True)
    api, body = join(stage)
    bad = check(api, body["recipient"], "short")
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "idempotency_key_invalid"
    # проверка не прошла (счёта нет) — ключ не запомнен, повтор снова честно отвечает ошибкой
    for _ in range(2):
        assert check(api, "KZ000000000000000000", KEY_A).status_code == 404
    assert not CheckKey.objects.exists()
    assert check(api, body["recipient"], KEY_A).status_code == 200


def test_key_and_transfer_are_saved_together(stage, ledger, monkeypatch):
    """Ключ не записался — перевода тоже нет: повтор не получит второй перевод рядом с первым."""
    flags.set_flag("auto_retry", True)
    api, body, added = enter(stage)

    def boom(*a, **k):
        raise RuntimeError("сбой записи ключа")

    monkeypatch.setattr(retry, "remember", boom)
    with pytest.raises(RuntimeError):
        check(api, body["recipient"], KEY_A)
    assert added() == (0, 0, 0)


def test_repeat_waits_for_the_first_request(stage, ledger, monkeypatch):
    """Пока первый запрос держит ключ, повтор ждёт; не дождался — честный отказ, второй перевод не создаётся."""
    flags.set_flag("auto_retry", True)
    api, body, added = enter(stage)
    lock = retry._lock_id(added.session.client, KEY_A)
    held, release = threading.Event(), threading.Event()

    def first_request():                                # «первый запрос» на своём соединении с базой
        conn = connections.create_connection("default")
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_lock(%s)", [lock])
                held.set()
                release.wait(20)
                cur.execute("SELECT pg_advisory_unlock(%s)", [lock])
        finally:
            conn.close()

    t = threading.Thread(target=first_request)
    t.start()
    try:
        assert held.wait(10)
        monkeypatch.setattr(retry, "LOCK_WAIT_SECONDS", 0.5)
        busy = check(api, body["recipient"], KEY_A)
        assert busy.status_code == 409 and busy.json()["error"]["code"] == "check_in_progress"
        assert added()[0] == 0
    finally:
        release.set()
        t.join(20)
    done = check(api, body["recipient"], KEY_A)         # ключ свободен — обычная проверка
    assert done.status_code == 200 and added()[0] == 1
    assert lock_is_free(lock)                           # блокировка после запроса снята


def test_lock_is_released_after_success_and_after_error(stage, ledger):
    flags.set_flag("auto_retry", True)
    api, body, added = enter(stage)
    assert check(api, "KZ000000000000000000", KEY_A).status_code == 404          # проверка упала
    assert lock_is_free(retry._lock_id(added.session.client, KEY_A))
    assert check(api, body["recipient"], KEY_B).status_code == 200
    assert check(api, body["recipient"], KEY_B).status_code == 200                # повтор
    assert lock_is_free(retry._lock_id(added.session.client, KEY_B))
    assert check(api, body["recipient"], KEY_B, amount="1").status_code == 409    # чужой перевод по ключу
    assert lock_is_free(retry._lock_id(added.session.client, KEY_B))


def test_reset_removes_sessions_with_keys(stage, ledger):
    """Сброс демо удаляет сессию вместе с её ключами повтора."""
    flags.set_flag("auto_retry", True)
    api, body, added = enter(stage)
    assert check(api, body["recipient"], KEY_A).status_code == 200
    operator = APIClient()
    operator.credentials(HTTP_X_STAGE_KEY="test-stage-key")
    assert operator.post(f"/api/stage/{stage.code}/reset").status_code == 200
    assert not CheckKey.objects.exists() and not DemoSession.objects.filter(id=body["session_id"]).exists()


def test_orphan_key_of_deleted_transfer_is_free(stage, ledger):
    """Прежняя версия кода удалила перевод, а строку ключа не знала — ключ не мешает новой проверке."""
    flags.set_flag("auto_retry", True)
    api, body, added = enter(stage)
    CheckKey.objects.create(client=added.session.client, key=KEY_A, transfer_id=uuid.uuid4())
    done = check(api, body["recipient"], KEY_A)
    assert done.status_code == 200 and added()[0] == 1
    assert CheckKey.objects.get(client=added.session.client, key=KEY_A).transfer_id == uuid.UUID(done.json()["transfer_id"])


def test_table_has_no_database_constraints_to_bank():
    """Откат на прежнюю версию кода: её удаление клиентов и переводов не должно упираться в эту таблицу."""
    with connection.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_constraint WHERE conrelid = 'features_checkkey'::regclass AND contype = 'f'")
        assert cur.fetchone()[0] == 0


def test_must_match():
    class T:
        recipient_account_id, amount = 5, 100

    retry.must_match(T, 5, 100)
    for rid, amount in ((6, 100), (5, 101), (None, 100)):
        with pytest.raises(InterventionError):
            retry.must_match(T, rid, amount)
