"""Правило «трубку положили» (флаг recent_call): недавний звонок + новый получатель."""
from types import SimpleNamespace

import pytest
from rest_framework.test import APIClient

from bank.models import Account
from flags import services as flags
from intervention import rules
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


def _result(score=20, recipient_score=5):
    return SimpleNamespace(score=score, recipient_score=recipient_score, rules=[],
                           reasons=[{"code": "A", "ru": "а", "kz": "ә"}, {"code": "B", "ru": "б", "kz": "б"},
                                    {"code": "C", "ru": "в", "kz": "в"}])


def test_rule_floors_and_reason_order():
    calm = _result()
    assert rules.apply_recent_call(calm, {"s_new_recipient": 1, "s_amount_ratio": 1.2}, {"recent_call_seconds": 120})
    assert calm.score == rules.RECENT_CALL_WARN_FLOOR and calm.rules == ["RECENT_CALL"]
    assert [r["code"] for r in calm.reasons] == ["RECENT_CALL", "A", "B"]     # правило первым, всего три
    assert calm.reasons[0]["rule"] is True and "2 мин" in calm.reasons[0]["ru"] and "2 минут" in calm.reasons[0]["kz"]

    flagged = _result()
    flagged.reasons[1]["code"] = "LEDGER_FLAG"
    rules.apply_recent_call(flagged, {"s_new_recipient": 1, "s_amount_ratio": 1}, {"recent_call_seconds": 60})
    assert [r["code"] for r in flagged.reasons] == ["LEDGER_FLAG", "RECENT_CALL", "A"]   # отметка реестра — главная

    big = _result()
    rules.apply_recent_call(big, {"s_new_recipient": 1, "s_amount_ratio": 40}, {"recent_call_seconds": 30})
    assert big.score == rules.RECENT_CALL_PAUSE_FLOOR

    risky = _result(score=90, recipient_score=80)
    rules.apply_recent_call(risky, {"s_new_recipient": 1, "s_amount_ratio": 1}, {"recent_call_seconds": 30})
    assert risky.score == 90                                                  # правило риск не понижает


@pytest.mark.parametrize("feats,signals", [
    ({"s_new_recipient": 0, "s_amount_ratio": 40}, {"recent_call_seconds": 60}),          # знакомый получатель
    ({"s_new_recipient": 1, "s_amount_ratio": 40}, {"recent_call_seconds": 31 * 60}),     # звонок был давно
    ({"s_new_recipient": 1, "s_amount_ratio": 40}, {"recent_call_seconds": 60, "on_call": True}),  # звонок ещё идёт
    ({"s_new_recipient": 1, "s_amount_ratio": 40}, {}),                                    # сигнала нет
    ({"s_new_recipient": 1, "s_amount_ratio": 40}, {"recent_call_seconds": float("nan")}),
    ({"s_new_recipient": 1, "s_amount_ratio": 40}, {"recent_call_seconds": float("inf")}),
])
def test_rule_does_not_fire(feats, signals):
    r = _result()
    assert not rules.apply_recent_call(r, feats, signals)
    assert r.score == 20 and r.rules == [] and len(r.reasons) == 3


def test_flag_off_ignores_signal(stage, ledger):
    api, body = join(stage)
    DemoSession.objects.update(call_ended_at=None)
    plain = check(api, body["recipient"]).json()
    with_signal = check(api, body["recipient"], {"on_call": False, "screen_share": False, "session_seconds": 45,
                                                 "recent_call_seconds": 60}).json()
    assert with_signal["risk"]["score"] == plain["risk"]["score"]
    assert "RECENT_CALL" not in [r["code"] for r in with_signal["risk"]["reasons"]]
    assert all("rule" not in r for r in with_signal["risk"]["reasons"])


def test_hung_up_scenario_on_stage(stage, operator, ledger):
    """Пролог: во время звонка подтвердить нельзя (409). Трубку положили — перевод ловит правило."""
    flags.set_flag("recent_call", True)
    api, body = join(stage)
    assert operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json").status_code == 200
    during = check(api, body["recipient"]).json()
    r = api.post("/api/transfers/confirm", {"transfer_id": during["transfer_id"]}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "call_active"
    api.post("/api/transfers/confirm", {"transfer_id": during["transfer_id"], "decision": "cancel"}, format="json")

    state = operator.post(f"/api/stage/{stage.code}/call", {"on_call": False}, format="json").json()
    assert state["pinned"]["call_ended_at"]
    after = check(api, body["recipient"]).json()
    first = after["risk"]["reasons"][0]
    assert first["code"] == "RECENT_CALL" and first["rule"] is True
    assert "ON_CALL" not in [x["code"] for x in after["risk"]["reasons"]]
    assert after["risk"]["level"] == "high" and after["action"] == "cooldown"
    assert not any(b["code"] == "call_active" for b in after["blockers"])     # блокировка по звонку уже не действует
    from bank.models import Transfer
    assert "RECENT_CALL" in Transfer.objects.get(id=after["transfer_id"]).features["_rules"]


def test_clean_recipient_after_call_gets_a_warning(stage, operator, ledger):
    """Спокойный счёт получателя и обычная сумма: без правила перевод прошёл бы, с правилом — как минимум вопросы."""
    flags.set_flag("recent_call", True)
    api, body = join(stage)
    session = DemoSession.objects.get(id=body["session_id"])
    stranger = (Account.objects.filter(bank_id=session.client.bank_id, owner__is_demo=False)
                .exclude(owner__in=[session.client_id, session.trusted_id])
                .exclude(id=session.scam_account_id).order_by("opened_at").first())
    payload = {"recipient_account": stranger.number, "amount": "3000",
               "signals": {"on_call": False, "screen_share": False, "session_seconds": 90}}
    before = api.post("/api/transfers/check", payload, format="json").json()
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": False}, format="json")
    after = api.post("/api/transfers/check", payload, format="json").json()
    assert after["risk"]["reasons"][0]["code"] == "RECENT_CALL"
    assert after["risk"]["score"] >= max(before["risk"]["score"], rules.RECENT_CALL_WARN_FLOOR)
    assert after["risk"]["level"] in ("medium", "high")


@pytest.mark.parametrize("bad", ["nan", "inf", -1, 10 ** 9])
def test_bad_signal_is_a_400_not_a_500(stage, ledger, bad):
    api, body = join(stage)
    r = check(api, body["recipient"], {"on_call": False, "screen_share": False, "session_seconds": 45,
                                       "recent_call_seconds": bad})
    assert r.status_code == 400


def test_client_value_is_ignored_on_stage(stage, ledger):
    """На сцене время конца звонка знает сервер: телефон не может «придумать» недавний звонок."""
    flags.set_flag("recent_call", True)
    api, body = join(stage)
    r = check(api, body["recipient"], {"on_call": False, "screen_share": False, "session_seconds": 45,
                                       "recent_call_seconds": 30}).json()
    assert "RECENT_CALL" not in [x["code"] for x in r["risk"]["reasons"]]
