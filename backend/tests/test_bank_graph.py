"""E5. Граф связей в кабинете банка: только настоящие переводы стенда вокруг счёта сессии на экране."""
import pytest
from rest_framework.test import APIClient

from bank.models import Transfer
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


def graph(operator, stage):
    return operator.get(f"/api/stage/{stage.code}/bank").json().get("graph")


def test_off_by_default_and_empty_without_session(stage, operator, ledger):
    join(stage)
    assert "graph" not in operator.get(f"/api/stage/{stage.code}/bank").json()
    flags.set_flag("bank_graph", True)
    assert graph(operator, stage) is not None
    operator.post(f"/api/stage/{stage.code}/reset")
    assert graph(operator, stage) is None


def test_graph_matches_transfers_of_the_account(stage, operator, ledger):
    flags.set_flag("bank_graph", True)
    join(stage)
    session = DemoSession.objects.get()
    drop = session.scam_account
    g = graph(operator, stage)
    roles = [n["role"] for n in g["nodes"]]
    assert roles.count("drop") == 1 and all(set(n) >= {"id", "account", "bank", "flagged"} for n in g["nodes"])
    assert "••••" in g["account"] and drop.number not in str(g)                 # номера — только с маской
    done_in = Transfer.objects.filter(recipient_account=drop, status="confirmed")
    assert g["totals"]["in_count"] == done_in.count() >= 5
    assert g["totals"]["senders"] == done_in.values("sender_account").distinct().count()
    assert all(e["seeded"] for e in g["edges"])                                 # до перевода зала — только история
    ids = {n["id"] for n in g["nodes"]}
    assert all(e["from"] in ids and e["to"] in ids for e in g["edges"])
    assert len([n for n in g["nodes"] if n["role"] in ("in", "both", "victim")]) <= 9


def test_live_attempt_appears_as_victim_edge(stage, operator, ledger):
    flags.set_flag("bank_graph", True)
    api, body = join(stage)
    r = check(api, body["recipient"], {"on_call": True, "screen_share": False, "session_seconds": 30})
    assert r.status_code == 200
    g = graph(operator, stage)
    victim = [n for n in g["nodes"] if n["role"] == "victim"]
    assert len(victim) == 1
    live = [e for e in g["edges"] if not e["seeded"]]
    assert len(live) == 1 and live[0]["from"] == victim[0]["id"] and live[0]["state"] == "pending"
    assert live[0]["sum"] == "1500000.00"

    api.post("/api/transfers/confirm", {"transfer_id": r.json()["transfer_id"], "decision": "cancel"}, format="json")
    g = graph(operator, stage)
    live = [e for e in g["edges"] if not e["seeded"]]
    assert live[0]["state"] == "stopped" and g["totals"]["stopped_count"] == 1
    assert g["totals"]["stopped_sum"] == "1500000.00"
