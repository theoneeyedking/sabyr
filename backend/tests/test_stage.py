"""Живое демо на сцене: вход по QR, изолированные сессии, пульт ведущего, рассылка событий."""
import asyncio

import pytest
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from rest_framework.test import APIClient

from bank.demo import DROP_ACCOUNT
from bank.models import Account, Client, Transfer
from ledgerclient import hashing
from stage.models import DemoSession, Stage
from stage import services

KEY = "test-stage-key"


@pytest.fixture
def stage(db, settings):
    settings.STAGE_KEY = KEY
    return Stage.objects.create(lang="ru")


@pytest.fixture
def operator():
    api = APIClient()
    api.credentials(HTTP_X_STAGE_KEY=KEY)
    return api


def drain(layer, channel) -> list:
    """Все сообщения, накопившиеся в канале (без ожидания новых)."""
    async def run():
        out = []
        while True:
            try:
                out.append(await asyncio.wait_for(layer.receive(channel), 0.2))
            except asyncio.TimeoutError:
                return out
    return async_to_sync(run)()


def join(stage, device_id=""):
    r = APIClient().post(f"/api/demo/{stage.code}/join", {"device_id": device_id}, format="json")
    assert r.status_code == 200, r.content
    body = r.json()
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Token {body['token']}")
    return api, body


def check(api, recipient, signals=None):
    return api.post("/api/transfers/check", {"recipient_account": recipient, "amount": "1500000",
                                             "signals": signals or {"on_call": False, "screen_share": False,
                                                                    "session_seconds": 45}}, format="json")


def test_join_creates_isolated_copy(stage, ledger):
    _, body = join(stage)
    session = DemoSession.objects.get(id=body["session_id"])
    assert body["client"]["full_name"] == "Гульнара Сейткали"
    assert body["client"]["lang"] == "ru"                       # язык сцены, а не исходной Гульнары
    assert body["client"]["trusted_contact"]["name"] == "Данияр Сейткали"
    assert body["recipient"] == session.scam_account.number != DROP_ACCOUNT
    assert body["client"]["account"]["balance"] == "2300000.00"
    # копии не видны на экране входа и не входят по client_id
    assert not Client.objects.get(id=session.client_id).is_demo
    # история Гульнары скопирована: перевод знакомым не новый получатель
    assert Transfer.objects.filter(sender_account__owner=session.client_id).count() >= 20
    stage.refresh_from_db()
    assert stage.pinned_id == session.id                        # первая сессия после сброса — на пульте


def test_same_device_continues_session(stage, ledger):
    _, a = join(stage, "phone-1")
    _, b = join(stage, "phone-1")
    _, c = join(stage, "phone-2")
    assert a["session_id"] == b["session_id"] != c["session_id"]


def test_call_from_operator_makes_risk_high(stage, operator, ledger):
    api, body = join(stage)
    r = operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    assert r.status_code == 200 and r.json()["pinned"]["on_call"] is True
    r = check(api, body["recipient"])                           # браузер прислал on_call=false
    assert r.status_code == 200, r.content
    res = r.json()
    assert res["risk"]["level"] == "high"
    assert "ON_CALL" in [x["code"] for x in res["risk"]["reasons"]]
    assert Transfer.objects.get(id=res["transfer_id"]).signals["on_call"] is True


def test_sessions_do_not_affect_each_other(stage, operator, ledger):
    api1, s1 = join(stage, "a")
    api2, s2 = join(stage, "b")
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    t1 = check(api1, s1["recipient"]).json()
    assert t1["trusted_request"]["status"] == "pending"
    r = operator.post(f"/api/stage/{stage.code}/trusted", {"decision": "decline"}, format="json")
    assert r.status_code == 200, r.content
    pinned = r.json()["pinned"]
    assert pinned["transfer"]["status"] == "declined"
    assert pinned["ledger"]["flagged"] is True
    assert hashing.account_hash(s1["recipient"]) in ledger.flags

    # вторая сессия: свой счёт мошенника, в реестре он чист
    t2 = check(api2, s2["recipient"], {"on_call": True, "screen_share": False, "session_seconds": 45}).json()
    assert t2["ledger"]["flagged"] is False
    assert "LEDGER_FLAG" not in [x["code"] for x in t2["risk"]["reasons"]]
    assert t2["risk"]["level"] == "high"


def test_operator_endpoints_need_key(stage, settings):
    anon = APIClient()
    assert anon.get(f"/api/stage/{stage.code}").status_code == 403
    assert anon.post(f"/api/stage/{stage.code}/reset").status_code == 403
    wrong = APIClient()
    wrong.credentials(HTTP_X_STAGE_KEY="wrong")
    assert wrong.get("/api/stage/current").status_code == 403
    settings.STAGE_KEY = ""                                     # без ключа в .env сцена выключена
    ok = APIClient()
    ok.credentials(HTTP_X_STAGE_KEY="")
    assert ok.get("/api/stage/current").status_code == 403


def test_unknown_stage_code(db):
    r = APIClient().post("/api/demo/nope/join", {}, format="json")
    assert r.status_code == 404 and r.json()["error"]["code"] == "stage_not_found"


def test_trusted_login_for_owner_phone(stage, operator, ledger):
    api, body = join(stage)
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    check(api, body["recipient"])
    r = operator.get(f"/api/stage/{stage.code}/trusted-login")
    assert r.status_code == 200
    owner = APIClient()
    owner.credentials(HTTP_AUTHORIZATION=f"Token {r.json()['token']}")
    items = owner.get("/api/trusted/incoming").json()["items"]
    assert len(items) == 1 and items[0]["status"] == "pending"
    assert owner.get("/api/demo/session").json()["role"] == "trusted"


def test_reset_removes_sessions(stage, operator, ledger):
    api, body = join(stage)
    check(api, body["recipient"])
    session = DemoSession.objects.get(id=body["session_id"])
    owners = [session.client_id, session.trusted_id, session.scam_account.owner_id]
    r = operator.post(f"/api/stage/{stage.code}/reset")
    assert r.status_code == 200 and r.json()["removed"] == 1 and r.json()["pinned"] is None
    assert not Client.objects.filter(id__in=owners).exists()
    assert not Account.objects.filter(number=body["recipient"]).exists()
    assert api.get("/api/demo/session").status_code == 401      # токен копии больше не действует
    # исходные герои не тронуты
    assert Account.objects.filter(number=DROP_ACCOUNT).exists()


def test_events_are_broadcast(stage, settings, ledger, django_capture_on_commit_callbacks):
    settings.CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    from channels import layers

    layers.channel_layers.backends.clear()
    layer = get_channel_layer()
    stage_ch = async_to_sync(layer.new_channel)()
    async_to_sync(layer.group_add)(services.stage_group(stage.id), stage_ch)

    with django_capture_on_commit_callbacks(execute=True):
        api, body = join(stage)
    msg = async_to_sync(layer.receive)(stage_ch)
    assert msg["payload"]["type"] == "state"
    assert msg["payload"]["state"]["pinned"]["id"] == body["session_id"]

    phone_ch = async_to_sync(layer.new_channel)()
    async_to_sync(layer.group_add)(services.session_group(body["session_id"]), phone_ch)
    op = APIClient()
    op.credentials(HTTP_X_STAGE_KEY=KEY)
    with django_capture_on_commit_callbacks(execute=True):
        op.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    assert async_to_sync(layer.receive)(phone_ch)["payload"] == {"type": "signals", "on_call": True}

    with django_capture_on_commit_callbacks(execute=True):
        check(api, body["recipient"])
    states = [m["payload"]["state"] for m in drain(layer, stage_ch)]
    assert states and states[-1]["pinned"]["transfer"]["risk"]["level"] == "high"
    assert {"type": "changed"} in [m["payload"] for m in drain(layer, phone_ch)]
    layers.channel_layers.backends.clear()
