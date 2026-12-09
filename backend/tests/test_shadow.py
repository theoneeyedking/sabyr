"""E1. Теневой режим: Sabyr считает и записывает, клиент видит обычный перевод."""
import pytest
from rest_framework.test import APIClient

from bank.models import Transfer
from features.models import ShadowDecision
from flags import services as flags
from ledgerclient.models import WarningEvidence
from stage.models import Stage
from trusted.models import TrustedRequest

from .test_stage import check, join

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


def test_off_by_default(stage, operator, ledger):
    api, body = join(stage)
    assert operator.post(f"/api/stage/{stage.code}/shadow", {"on": True}, format="json").status_code == 404
    assert operator.post(f"/api/stage/{stage.code}/shadow-run").status_code == 404
    assert "shadow" not in operator.get(f"/api/stage/{stage.code}").json()
    assert "shadow" not in operator.get(f"/api/stage/{stage.code}/bank").json()
    t = check(api, body["recipient"]).json()
    assert t["action"] != "allow" and not ShadowDecision.objects.exists()      # основной сценарий без изменений


def test_flag_alone_changes_nothing_until_the_operator_turns_it_on(stage, operator, ledger):
    flags.set_flag("shadow_mode", True)
    api, body = join(stage)
    t = check(api, body["recipient"]).json()
    assert t["action"] != "allow" and t["risk"]["level"] == "high"
    assert not ShadowDecision.objects.exists()


def test_client_in_shadow_sees_an_ordinary_transfer_and_the_bank_sees_the_decision(stage, operator, ledger):
    flags.set_flag("shadow_mode", True)
    api, body = join(stage)
    assert APIClient().post(f"/api/stage/{stage.code}/shadow", {"on": True}, format="json").status_code == 403
    state = operator.post(f"/api/stage/{stage.code}/shadow", {"on": True}, format="json").json()
    assert state["shadow"] == {"on": True, "decisions": 0}

    t = check(api, body["recipient"]).json()
    # клиент: обычный перевод — без предупреждения, причин, паузы и запроса доверенному лицу
    assert t["action"] == "allow" and t["risk"]["level"] == "low" and t["risk"]["scheme"] is None
    assert t["cooldown_until"] is None and t["trusted_request"] is None
    transfer = Transfer.objects.get(id=t["transfer_id"])
    assert transfer.status == Transfer.Status.ALLOWED
    assert not TrustedRequest.objects.filter(transfer=transfer).exists()
    assert not WarningEvidence.objects.filter(transfer=transfer).exists()     # предупреждения не было — в журнале пусто

    # банк: что Sabyr сделал бы
    d = ShadowDecision.objects.get(transfer=transfer)
    assert d.level == "high" and d.score >= 70 and len(d.detail["reasons"]) == 3
    cab = operator.get(f"/api/stage/{stage.code}/bank").json()["shadow"]
    assert cab["on"] is True and cab["summary"] == {"total": 1, "would_pause": 1, "would_warn": 0, "sum": "1500000.00"}
    row = cab["decisions"][0]
    assert row["would"] == "pause" and row["status"] == "allowed" and len(row["reasons"]) == 3
    assert body["recipient"] not in str(cab)                                   # номер счёта замаскирован

    # выключили — следующий перевод снова с паузой
    operator.post(f"/api/stage/{stage.code}/shadow", {"on": False}, format="json")
    assert check(api, body["recipient"]).json()["action"] != "allow"


def test_shadow_run_from_the_control(stage, operator, ledger):
    flags.set_flag("shadow_mode", True)
    api, body = join(stage)
    state = operator.post(f"/api/stage/{stage.code}/shadow-run").json()
    assert state["shadow"] == {"on": False, "decisions": 1}                    # прогон не включает режим телефону
    assert check(api, body["recipient"]).json()["action"] != "allow"           # телефон — как обычно
    assert ShadowDecision.objects.count() == 1


def test_flag_off_returns_the_session_to_normal(stage, operator, ledger):
    flags.set_flag("shadow_mode", True)
    api, body = join(stage)
    operator.post(f"/api/stage/{stage.code}/shadow", {"on": True}, format="json")
    operator.post("/api/stage/flags", {"key": "shadow_mode", "enabled": False}, format="json")
    assert check(api, body["recipient"]).json()["action"] != "allow"
    operator.post("/api/stage/flags", {"key": "shadow_mode", "enabled": True}, format="json")
    assert operator.get(f"/api/stage/{stage.code}").json()["shadow"]["on"] is False


def test_shadow_and_fake_shop_do_not_leak_into_each_other(stage, operator, ledger):
    flags.set_flag("shadow_mode", True)
    flags.set_flag("fake_shop", True)
    api, _ = join(stage)
    operator.post(f"/api/stage/{stage.code}/shadow", {"on": True}, format="json")
    assert api.get("/api/scenario").json() == {"kind": None}                   # телефон о теневом режиме не знает
    assert operator.get(f"/api/stage/{stage.code}").json()["scenario"] == {"kind": None}
