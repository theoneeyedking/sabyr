"""B2 «Досье спора» и B5 «Прошло без вопросов» — дополнения кабинета банка за флагами."""
import pytest
from rest_framework.test import APIClient

from bank.models import Account
from flags import services as flags
from stage.models import DemoSession, Stage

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


def _stopped_transfer(stage, operator):
    api, body = join(stage)
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    t = check(api, body["recipient"]).json()
    api.post("/api/assistant/message", {"transfer_id": t["transfer_id"]}, format="json")
    api.post("/api/assistant/message", {"transfer_id": t["transfer_id"], "text": "Мне позвонили из банка"}, format="json")
    operator.post(f"/api/stage/{stage.code}/trusted", {"decision": "decline"}, format="json")
    return api, body, t["transfer_id"]


def test_bank_response_is_unchanged_with_flags_off(stage, operator, ledger):
    _stopped_transfer(stage, operator)
    data = operator.get(f"/api/stage/{stage.code}/bank").json()
    assert "no_questions" not in data and "dossier" not in data
    assert set(data) == {"code", "lang", "counters", "feed", "feed_total", "accounts"}


def test_dossier_needs_flag_key_and_own_stage(stage, operator, ledger):
    _, _, tid = _stopped_transfer(stage, operator)
    url = f"/api/stage/{stage.code}/dossier/{tid}"
    assert operator.get(url).status_code == 404                      # флаг выключен
    flags.set_flag("dispute_dossier", True)
    assert APIClient().get(url).status_code == 403                   # без ключа ведущего
    other = Stage.objects.create()
    assert operator.get(f"/api/stage/{other.code}/dossier/{tid}").status_code == 404   # чужая сцена
    assert operator.get(f"/api/stage/{stage.code}/dossier/00000000-0000-0000-0000-000000000000").status_code == 404


def test_dossier_contents(stage, operator, ledger):
    flags.set_flag("dispute_dossier", True)
    _, body, tid = _stopped_transfer(stage, operator)
    d = operator.get(f"/api/stage/{stage.code}/dossier/{tid}").json()
    assert d["status"] == "declined" and d["amount"] == "1500000.00"
    assert d["shown"]["score"] >= 70 and len(d["shown"]["reasons"]) == 3
    assert all(r["ru"] and r["kz"] for r in d["shown"]["reasons"])
    assert [m["role"] for m in d["dialogue"]][:2] == ["assistant", "user"]
    assert d["dialogue"][1]["text"] == "Мне позвонили из банка"
    assert d["trusted"]["status"] == "declined" and d["trusted"]["responded_at"]
    assert [r["response"] for r in d["records"]] == ["WARNING_SHOWN", "DECLINED_BY_TRUSTED_PERSON"]
    assert all(r["in_ledger"] and r["tx_id"] for r in d["records"])
    assert d["check"]["verified"] is True and d["check"]["warning_matches"] is True
    # в досье нет полного номера счёта получателя и полной фамилии клиента
    text = str(d)
    assert body["recipient"] not in text
    session = DemoSession.objects.get(id=body["session_id"])
    assert session.client.full_name not in text
    assert operator.get(f"/api/stage/{stage.code}/bank").json()["dossier"] is True


def test_no_questions_rate_counts_real_transfers(stage, operator, ledger):
    flags.set_flag("no_questions_rate", True)
    assert operator.get(f"/api/stage/{stage.code}/bank").json()["no_questions"] == {"checked": 0, "passed": 0, "share": None}
    api, body = join(stage)
    session = DemoSession.objects.get(id=body["session_id"])
    son = Account.objects.get(owner=session.trusted)
    calm = api.post("/api/transfers/check", {"recipient_account": son.number, "amount": "5000",
                                             "signals": {"on_call": False, "screen_share": False, "session_seconds": 90}},
                    format="json").json()
    assert calm["risk"]["level"] == "low"                             # сыну, привычная сумма — без вопросов
    check(api, body["recipient"])                                     # на счёт мошенника — пауза
    assert operator.get(f"/api/stage/{stage.code}/bank").json()["no_questions"] == {"checked": 2, "passed": 1, "share": 50}


def test_no_dossier_for_second_act_and_seeded_history(stage, operator, ledger):
    """Второй акт — клиент другого банка, залитая история — не спор: досье по ним не строится."""
    from bank.models import Transfer

    flags.set_flag("dispute_dossier", True)
    _, body, _ = _stopped_transfer(stage, operator)
    session = DemoSession.objects.get(id=body["session_id"])
    act2 = operator.post(f"/api/stage/{stage.code}/second-act").json()
    second = Transfer.objects.filter(recipient_account=session.scam_account).exclude(
        sender_account__owner=session.client).order_by("-created_at").first()
    assert act2 and second is not None
    assert operator.get(f"/api/stage/{stage.code}/dossier/{second.id}").status_code == 404
    old = Transfer.objects.filter(sender_account__owner=session.client, created_at__lt=session.created_at).first()
    assert old is not None
    assert operator.get(f"/api/stage/{stage.code}/dossier/{old.id}").status_code == 404
