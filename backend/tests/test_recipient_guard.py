"""E3. Sabyr для получателя: предупреждение владельцу счёта, похожего на транзитный."""
import pytest
from rest_framework.test import APIClient

from features.models import RecipientReport
from flags import services as flags
from stage.models import DemoSession, Stage

from .test_stage import join

pytestmark = pytest.mark.django_db
KEY = "test-stage-key"


@pytest.fixture
def stage(db, settings):
    settings.STAGE_KEY = KEY
    return Stage.objects.create()


@pytest.fixture
def operator():
    api = APIClient()
    api.credentials(HTTP_X_STAGE_KEY=KEY)
    return api


def owner_api(stage, operator):
    r = operator.get(f"/api/stage/{stage.code}/recipient-login")
    assert r.status_code == 200, r.content
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Token {r.json()['token']}")
    return api, r.json()


def test_off_by_default(stage, operator, ledger):
    api, _ = join(stage)
    assert api.get("/api/recipient-guard").status_code == 404
    assert api.post("/api/recipient-guard/report").status_code == 404
    assert operator.get(f"/api/stage/{stage.code}/recipient-login").status_code == 404
    assert "recipient_guard" not in operator.get(f"/api/stage/{stage.code}").json()
    assert "recipient_reports" not in operator.get(f"/api/stage/{stage.code}/bank").json()


def test_login_needs_operator_key_and_session(stage, operator, ledger):
    flags.set_flag("recipient_guard", True)
    assert operator.get(f"/api/stage/{stage.code}/recipient-login").status_code == 409   # никто не зашёл по QR
    join(stage)
    assert APIClient().get(f"/api/stage/{stage.code}/recipient-login").status_code == 403
    _, body = owner_api(stage, operator)
    session = DemoSession.objects.get()
    assert body["client"]["account"]["number"] == session.scam_account.number
    assert operator.get(f"/api/stage/{stage.code}").json()["recipient_guard"] is True


def test_owner_of_drop_like_account_is_warned(stage, operator, ledger):
    flags.set_flag("recipient_guard", True)
    join(stage)
    api, _ = owner_api(stage, operator)
    data = api.get("/api/recipient-guard").json()
    assert data["show"] is True and data["source"] == "rules" and data["reported_at"] is None
    assert len(data["signs"]) >= 2 and {s["code"] for s in data["signs"]} <= {"INBOUND_BURST", "MANY_STRANGERS", "FAST_CASHOUT"}
    assert data["incoming_24h"] >= 5
    kz = api.get("/api/recipient-guard", HTTP_ACCEPT_LANGUAGE="kz").json()
    assert kz["signs"][0]["text"] != data["signs"][0]["text"]


def test_ordinary_client_sees_nothing(stage, operator, ledger):
    flags.set_flag("recipient_guard", True)
    api, _ = join(stage)   # Гульнара: обычный счёт
    assert api.get("/api/recipient-guard").json() == {"show": False}


def test_report_is_saved_once_and_shown_in_cabinet(stage, operator, ledger):
    flags.set_flag("recipient_guard", True)
    join(stage)
    api, body = owner_api(stage, operator)
    first = api.post("/api/recipient-guard/report").json()
    assert first["show"] is True and first["reported_at"]
    again = api.post("/api/recipient-guard/report").json()
    assert again["reported_at"] == first["reported_at"] and RecipientReport.objects.count() == 1
    rows = operator.get(f"/api/stage/{stage.code}/bank").json()["recipient_reports"]
    number = body["client"]["account"]["number"]
    assert len(rows) == 1 and rows[0]["account"] == f"{number[:4]} •••• {number[-4:]}"
    assert rows[0]["incoming_24h"] >= 5 and len(rows[0]["signs"]) >= 2


def test_reset_removes_reports(stage, operator, ledger):
    flags.set_flag("recipient_guard", True)
    join(stage)
    api, _ = owner_api(stage, operator)
    api.post("/api/recipient-guard/report")
    assert operator.post(f"/api/stage/{stage.code}/reset").status_code == 200
    assert RecipientReport.objects.count() == 0
