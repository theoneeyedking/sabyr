"""E7. «Сейф»: сумма, которую нельзя перевести без паузы 24 часа и доверенного лица."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from bank.models import Transfer
from features.models import Safe
from flags import services as flags
from trusted.models import TrustedRequest
from stage.models import DemoSession, Stage

from .test_stage import join

pytestmark = pytest.mark.django_db
CALM = {"on_call": False, "screen_share": False, "session_seconds": 90}


@pytest.fixture
def phone(db, settings, ledger):
    settings.STAGE_KEY = "k"
    api, _ = join(Stage.objects.create())
    session = DemoSession.objects.get()
    return api, session


def to_son(api, session, amount):
    """Перевод сыну — знакомому получателю: без сейфа такой проходит без вопросов."""
    return api.post("/api/transfers/check", {"recipient_account": session.trusted.main_account.number,
                                             "amount": str(amount), "signals": CALM}, format="json")


def test_off_by_default(phone):
    api, session = phone
    assert api.get("/api/safe").status_code == 404
    assert api.put("/api/safe", {"amount": "100000"}, format="json").status_code == 404
    Safe.objects.create(client=session.client, amount=session.client.main_account.balance)
    assert to_son(api, session, 20000).json()["risk"]["level"] == "low"      # флаг выключен — правило молчит


def test_set_and_validate(phone):
    flags.set_flag("safe", True)
    api, session = phone
    balance = session.client.main_account.balance
    assert api.get("/api/safe").json()["amount"] is None
    assert api.put("/api/safe", {"amount": "abc"}, format="json").status_code == 400
    assert api.put("/api/safe", {"amount": "-5"}, format="json").status_code == 400
    assert api.put("/api/safe", {"amount": "10.5"}, format="json").status_code == 400
    r = api.put("/api/safe", {"amount": str(balance + 1)}, format="json")
    assert r.status_code == 400 and r.json()["error"]["code"] == "above_balance"
    data = api.put("/api/safe", {"amount": "500000"}, format="json").json()
    assert Decimal(data["amount"]) == 500000 and data["pending"] is None and data["pause_hours"] == 24


def test_transfer_touching_safe_is_paused_for_a_day(phone):
    flags.set_flag("safe", True)
    api, session = phone
    balance = session.client.main_account.balance
    assert to_son(api, session, 20000).json()["risk"]["level"] == "low"      # сейфа ещё нет
    api.put("/api/safe", {"amount": str(int(balance) - 10000)}, format="json")

    small = to_son(api, session, 5000).json()                              # сейф не затронут
    assert small["risk"]["level"] == "low"

    body = to_son(api, session, 20000).json()                              # остаток стал бы меньше сейфа
    assert body["risk"]["level"] == "high" and body["risk"]["score"] >= 75
    first = body["risk"]["reasons"][0]
    assert first["code"] == "SAFE" and first.get("rule") is True and "сейф" in first["text"].lower()
    transfer = Transfer.objects.get(id=body["transfer_id"])
    assert "SAFE" in transfer.features["_rules"]
    left = transfer.cooldown_until - timezone.now()
    assert timedelta(hours=23, minutes=59) < left <= timedelta(hours=24)
    assert TrustedRequest.objects.filter(transfer=transfer).exists()       # доверенное лицо спрошено
    r = api.post("/api/transfers/confirm", {"transfer_id": body["transfer_id"]}, format="json")
    assert r.status_code == 409                                            # подтвердить сразу нельзя


def test_decrease_takes_a_day_increase_is_instant(phone):
    flags.set_flag("safe", True)
    api, session = phone
    api.put("/api/safe", {"amount": "300000"}, format="json")
    data = api.put("/api/safe", {"amount": "400000"}, format="json").json()
    assert Decimal(data["amount"]) == 400000 and data["pending"] is None

    data = api.put("/api/safe", {"amount": "0"}, format="json").json()     # «обнулите сейф» — только через сутки
    assert Decimal(data["amount"]) == 400000 and Decimal(data["pending"]["amount"]) == 0
    assert Decimal(api.delete("/api/safe").json()["amount"]) == 400000 and api.get("/api/safe").json()["pending"] is None

    api.put("/api/safe", {"amount": "100000"}, format="json")
    Safe.objects.update(pending_at=timezone.now() - timedelta(minutes=1))  # сутки прошли
    data = api.get("/api/safe").json()
    assert Decimal(data["amount"]) == 100000 and data["pending"] is None

    api.put("/api/safe", {"amount": "0"}, format="json")
    Safe.objects.update(pending_at=timezone.now() - timedelta(minutes=1))
    assert api.get("/api/safe").json()["amount"] is None and Safe.objects.count() == 0
