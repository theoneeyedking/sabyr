"""E8 сводка схем и E9 метки аналитика в кабинете банка."""
import pytest
from rest_framework.test import APIClient

from assistant.models import AssistantMessage
from features.models import AnalystLabel
from flags import services as flags
from stage.models import DemoSession, Stage

from .test_stage import check, join

pytestmark = pytest.mark.django_db
KEY = "test-stage-key"
CALL = {"on_call": True, "screen_share": False, "session_seconds": 30}


@pytest.fixture
def stage(db, settings):
    settings.STAGE_KEY = KEY
    return Stage.objects.create()


@pytest.fixture
def operator():
    api = APIClient()
    api.credentials(HTTP_X_STAGE_KEY=KEY)
    return api


def cabinet(operator, stage):
    return operator.get(f"/api/stage/{stage.code}/bank").json()


def paused(stage):
    api, body = join(stage)
    r = check(api, body["recipient"], CALL)
    assert r.status_code == 200 and r.json()["risk"]["level"] == "high"
    return api, r.json()["transfer_id"]


def test_off_by_default(stage, operator, ledger):
    _, tid = paused(stage)
    data = cabinet(operator, stage)
    assert "schemes" not in data and "labels" not in data
    r = operator.post(f"/api/stage/{stage.code}/label", {"transfer_id": tid, "label": "confirmed"}, format="json")
    assert r.status_code == 404


def test_scheme_summary_is_anonymous(stage, operator, ledger):
    flags.set_flag("scheme_summary", True)
    api, tid = paused(stage)
    session = DemoSession.objects.get()
    AssistantMessage.objects.create(transfer_id=tid, role="assistant", text="Вас кто-то попросил сделать перевод?")
    AssistantMessage.objects.create(transfer_id=tid, role="user", text="Да")
    AssistantMessage.objects.create(transfer_id=tid, role="user",
                                    text=f"Мне позвонили из банка, я {session.client.full_name}, мой номер +7 701 123 45 67")
    api.post("/api/transfers/confirm", {"transfer_id": tid, "decision": "cancel"}, format="json")
    # небольшая сумма: крупный перевод ночью сам по себе не «низкий риск», и тест зависел бы от времени суток
    calm = api.post("/api/transfers/check", {"recipient_account": session.trusted.main_account.number, "amount": "20000",
                                             "signals": {"on_call": False, "screen_share": False, "session_seconds": 90}},
                    format="json").json()
    assert calm["risk"]["level"] == "low"

    s = cabinet(operator, stage)["schemes"]
    assert s["total"] == 1 and len(s["schemes"]) == 1          # обычный перевод сыну в сводку не попал
    row = s["schemes"][0]
    assert row["count"] == 1 and row["paused"] == 1 and row["title"]
    assert row["outcomes"] == {"cancelled": 1, "declined": 0, "confirmed": 0, "pending": 0}
    assert row["stopped_sum"] == "1500000.00"
    assert row["answers"] == {"yes": 1, "no": 0, "unsure": 0, "other": 1}
    assert len(row["reasons"]) >= 1 and all(r["count"] == 1 and r["text"] for r in row["reasons"])
    text = str(s)
    first, last = session.client.full_name.split()[:2]
    assert last not in text and "701 123" not in text           # имя и телефон вычищены
    assert session.scam_account.number not in text and session.client.main_account.number not in text


def test_labels_are_saved_and_counted(stage, operator, ledger):
    flags.set_flag("analyst_labels", True)
    flags.set_flag("scheme_summary", True)
    _, tid = paused(stage)
    _, other = paused(stage)
    url = f"/api/stage/{stage.code}/label"
    assert APIClient().post(url, {"transfer_id": tid, "label": "confirmed"}, format="json").status_code == 403
    assert operator.post(url, {"transfer_id": tid, "label": "maybe"}, format="json").status_code == 400
    missing = "00000000-0000-0000-0000-000000000000"
    assert operator.post(url, {"transfer_id": missing, "label": "confirmed"}, format="json").status_code == 404

    r = operator.post(url, {"transfer_id": tid, "label": "confirmed"}, format="json")
    assert r.status_code == 200 and r.json()["marks"] == {tid: "confirmed"}
    operator.post(url, {"transfer_id": other, "label": "false_positive"}, format="json")
    data = cabinet(operator, stage)
    assert data["labels"]["summary"] == {"confirmed": 1, "false_positive": 1, "unlabeled": 0, "precision": 50}
    assert data["schemes"]["schemes"][0]["labels"] == {"confirmed": 1, "false_positive": 1}

    operator.post(url, {"transfer_id": other, "label": "confirmed"}, format="json")       # метку можно сменить
    assert AnalystLabel.objects.count() == 2 and cabinet(operator, stage)["labels"]["summary"]["precision"] == 100
    operator.post(url, {"transfer_id": other, "label": None}, format="json")              # и снять
    assert cabinet(operator, stage)["labels"]["summary"] == {
        "confirmed": 1, "false_positive": 0, "unlabeled": 1, "precision": 100}
