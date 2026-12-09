"""B6. Сценарий «Фейковый магазин»: без звонка, спокойный отправитель — перевод ловит модель получателя."""
import pytest
from rest_framework.test import APIClient

from flags import services as flags
from stage.models import DemoSession, Stage

from .test_stage import join

pytestmark = pytest.mark.django_db
KEY = "test-stage-key"
CALM = {"on_call": False, "screen_share": False, "session_seconds": 90}


@pytest.fixture
def stage(db, settings):
    settings.STAGE_KEY = KEY
    return Stage.objects.create()


@pytest.fixture
def operator():
    api = APIClient()
    api.credentials(HTTP_X_STAGE_KEY=KEY)
    return api


def test_off_by_default(stage, operator, ledger):
    api, _ = join(stage)
    assert operator.post(f"/api/stage/{stage.code}/scenario", {"kind": "fake_shop"}, format="json").status_code == 404
    assert api.get("/api/scenario").status_code == 404
    assert "scenario" not in operator.get(f"/api/stage/{stage.code}").json()


def test_needs_operator_key_and_known_kind(stage, operator, ledger):
    flags.set_flag("fake_shop", True)
    join(stage)
    assert APIClient().post(f"/api/stage/{stage.code}/scenario", {"kind": "fake_shop"}, format="json").status_code == 403
    assert operator.post(f"/api/stage/{stage.code}/scenario", {"kind": "other"}, format="json").status_code == 400


def test_fake_shop_is_caught_by_recipient_model_without_a_call(stage, operator, ledger):
    flags.set_flag("fake_shop", True)
    flags.set_flag("recent_call", True)
    api, body = join(stage)
    # звонок был и закончился — сценарий магазина снимает и его след: схема без звонка
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": False}, format="json")
    state = operator.post(f"/api/stage/{stage.code}/scenario", {"kind": "fake_shop"}, format="json").json()
    assert state["scenario"] == {"kind": "fake_shop"}
    session = DemoSession.objects.get(id=body["session_id"])
    assert session.on_call is False and session.call_ended_at is None

    mine = api.get("/api/scenario").json()
    assert mine == {"kind": "fake_shop", "amount": "45000", "recipient": body["recipient"]}

    t = api.post("/api/transfers/check", {"recipient_account": mine["recipient"], "amount": mine["amount"],
                                          "signals": CALM}, format="json").json()
    codes = [r["code"] for r in t["risk"]["reasons"]]
    assert t["action"] != "allow" and t["risk"]["level"] == "high"
    assert "RECENT_CALL" not in codes and "ON_CALL" not in codes       # звонка нет — причины только про получателя
    assert t["risk"]["recipient_score"] > 70 > t["risk"]["sender_score"]

    # вернуть основной сценарий; выключение флага и сброс тоже очищают
    assert operator.post(f"/api/stage/{stage.code}/scenario", {"kind": ""}, format="json").json()["scenario"] == {"kind": None}
    assert api.get("/api/scenario").json() == {"kind": None}
    operator.post(f"/api/stage/{stage.code}/scenario", {"kind": "fake_shop"}, format="json")
    operator.post("/api/stage/flags", {"key": "fake_shop", "enabled": False}, format="json")
    operator.post("/api/stage/flags", {"key": "fake_shop", "enabled": True}, format="json")
    assert api.get("/api/scenario").json() == {"kind": None}


def test_not_during_a_call_and_a_new_call_ends_the_scenario(stage, operator, ledger):
    flags.set_flag("fake_shop", True)
    api, _ = join(stage)
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    r = operator.post(f"/api/stage/{stage.code}/scenario", {"kind": "fake_shop"}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "call_active"      # посреди звонка не включается
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": False}, format="json")
    operator.post(f"/api/stage/{stage.code}/scenario", {"kind": "fake_shop"}, format="json")
    state = operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json").json()
    assert state["scenario"] == {"kind": None} and api.get("/api/scenario").json() == {"kind": None}


def test_scenario_only_for_the_session_on_screen(stage, operator, ledger):
    flags.set_flag("fake_shop", True)
    first, _ = join(stage)
    _, other = join(stage)
    operator.post(f"/api/stage/{stage.code}/scenario", {"kind": "fake_shop"}, format="json")
    assert first.get("/api/scenario").json()["kind"] == "fake_shop"
    operator.post(f"/api/stage/{stage.code}/pin", {"session_id": other["session_id"]}, format="json")
    assert first.get("/api/scenario").json() == {"kind": None}
