"""Живое демо на сцене: вход по QR, изолированные сессии, пульт ведущего, рассылка событий."""
import asyncio

import pytest
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.utils import timezone
from rest_framework.test import APIClient

from bank.demo import DROP_ACCOUNT
from bank.models import Account, Client, Transfer
from ledgerclient import hashing
from stage.models import DemoSession, Stage

from .conftest import HEX64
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


# --------------------------------------------------------------------------- зал у QR, второй акт, готовность
class CountingLLM:
    """Провайдер, который только считает обращения (ответ не проходит проверку — причины остаются шаблонными)."""
    name = "anthropic"

    def __init__(self):
        self.calls = 0

    def generate(self, system, messages, **kwargs):
        self.calls += 1
        return "{}"


@pytest.fixture
def llm():
    from assistant import providers

    fake = CountingLLM()
    providers.set_provider_override(fake)
    yield fake
    providers.set_provider_override(None)


def test_llm_only_for_session_on_screen(stage, operator, ledger, llm):
    api1, s1 = join(stage, "volunteer")
    api2, s2 = join(stage, "spectator")
    call = {"on_call": True, "screen_share": False, "session_seconds": 45}

    t2 = check(api2, s2["recipient"], call).json()             # зритель: сессия не на экране
    assert t2["risk"]["level"] == "high" and len(t2["risk"]["reasons"]) == 3
    r = api2.post("/api/assistant/message", {"transfer_id": t2["transfer_id"]}, format="json").json()
    assert r["provider"] == "static" and r["reply"]["text"]
    assert llm.calls == 0

    t1 = check(api1, s1["recipient"], call).json()             # доброволец: сессия на экране
    api1.post("/api/assistant/message", {"transfer_id": t1["transfer_id"]}, format="json")
    assert llm.calls == 2                                       # причины и первая реплика помощника

    # ведущий переключил экран на зрителя — теперь LLM у него
    operator.post(f"/api/stage/{stage.code}/pin", {"session_id": s2["session_id"]}, format="json")
    api2.post("/api/assistant/message", {"transfer_id": t2["transfer_id"], "text": "Мне позвонили из банка"}, format="json")
    assert llm.calls == 3


def test_llm_for_everyone_when_policy_is_off(stage, ledger, llm, settings):
    settings.STAGE_LLM_PINNED_ONLY = False
    join(stage, "a")
    api2, s2 = join(stage, "b")
    check(api2, s2["recipient"], {"on_call": True, "screen_share": False, "session_seconds": 45})
    assert llm.calls == 1


def test_full_stage_ends_oldest_session_not_on_screen(stage, ledger, monkeypatch):
    monkeypatch.setattr(services, "MAX_SESSIONS_PER_STAGE", 3)
    apis = [join(stage, f"phone-{i}") for i in range(3)]
    first, second = apis[0][1]["session_id"], apis[1][1]["session_id"]
    _, extra = join(stage, "volunteer")                         # четвёртый вход: отказа нет
    ids = set(DemoSession.objects.filter(stage=stage).values_list("id", flat=True))
    assert len(ids) == 3 and extra["session_id"] in ids
    assert first in ids                                         # сессия на экране не трогается
    assert second not in ids                                    # завершена самая старая из остальных
    assert apis[1][0].get("/api/demo/session").status_code == 401
    assert apis[0][0].get("/api/demo/session").status_code == 200


def test_second_act_bank_b_sees_flag_from_ledger(stage, operator, ledger):
    api, body = join(stage)
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    r = operator.post(f"/api/stage/{stage.code}/second-act")
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_flagged"   # первого акта ещё не было

    check(api, body["recipient"])
    assert operator.post(f"/api/stage/{stage.code}/second-act").status_code == 409
    operator.post(f"/api/stage/{stage.code}/trusted", {"decision": "decline"}, format="json")

    r = operator.post(f"/api/stage/{stage.code}/second-act")
    assert r.status_code == 200, r.content
    act = r.json()["pinned"]["second_act"]
    assert act["sender"] == {"name": "Айдос Нурланов", "bank": "Банк Б"}
    assert act["risk"]["score"] >= 85 and act["risk"]["level"] == "high"
    assert act["from_ledger"] is True and "LEDGER_FLAG" in [x["code"] for x in act["risk"]["reasons"]]
    assert act["flagged_by"] == ["Банк А"]
    # Банк Б прочитал отметку из реестра и записал туда своё предупреждение
    assert ("get_flags", "B", hashing.account_hash(body["recipient"])) in ledger.calls
    assert any(c[0] == "warning" and c[1] == "B" for c in ledger.calls)
    # первый акт на экране остался прежним, деньги Айдоса на месте
    assert r.json()["pinned"]["transfer"]["status"] == "declined"
    assert Account.objects.get(number="KZ55SBB0000000000034").balance > 0

    again = operator.post(f"/api/stage/{stage.code}/second-act")  # повторное нажатие — тот же перевод
    assert again.status_code == 200
    assert Transfer.objects.filter(recipient_account__number=body["recipient"],
                                   sender_account__number="KZ55SBB0000000000034").count() == 1

    operator.post(f"/api/stage/{stage.code}/reset")              # сброс убирает и перевод второго акта
    assert not Transfer.objects.filter(sender_account__number="KZ55SBB0000000000034",
                                       status__in=["cooldown", "warned"]).exists()


def test_second_act_waits_for_flag_in_block(stage, operator, ledger):
    from ledgerclient.models import LedgerOutbox

    api, body = join(stage)
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    check(api, body["recipient"])
    operator.post(f"/api/stage/{stage.code}/trusted", {"decision": "decline"}, format="json")
    LedgerOutbox.objects.filter(kind="flag_account").update(status="pending")   # отметка ещё не в блоке
    r = operator.post(f"/api/stage/{stage.code}/second-act")
    assert r.status_code == 409 and r.json()["error"]["code"] == "flag_pending"


def test_health_report(stage, operator, ledger, settings):
    assert APIClient().get("/api/stage/health").status_code == 403
    settings.LLM_API_KEY, settings.LLM_DAILY_LIMIT = "k", 200
    body = operator.get("/api/stage/health").json()
    checks = {c["id"]: c for c in body["checks"]}
    assert set(checks) == {"backend", "seed", "redis", "ledger", "llm", "stage", "secrets"}
    assert checks["seed"]["status"] == "ok" and checks["ledger"]["status"] == "ok"
    assert checks["llm"]["status"] == "ok" and checks["llm"]["left"] == 200
    assert body["status"] in ("ok", "warn")                     # без Redis в тестах — предупреждение, не отказ

    ledger.down = True                                          # реестр лежит — показывать нельзя
    body = operator.get("/api/stage/health").json()
    assert body["status"] == "fail"
    assert {c["id"]: c["status"] for c in body["checks"]}["ledger"] == "fail"


def test_health_llm_limit_exhausted(stage, operator, ledger, settings):
    from assistant.models import LLMUsage
    from django.utils import timezone

    settings.LLM_API_KEY, settings.LLM_DAILY_LIMIT = "k", 5
    LLMUsage.objects.create(day=timezone.localdate(), calls=5)
    checks = {c["id"]: c for c in operator.get("/api/stage/health").json()["checks"]}
    assert checks["llm"]["status"] == "fail" and checks["llm"]["left"] == 0
    probe = operator.post("/api/stage/health/llm").json()       # проба честно сообщает, что лимит исчерпан
    assert probe["status"] == "fail"


def test_ledger_queue_serves_session_on_screen_first(stage, operator, ledger, settings):
    """Очередь в реестр последовательная: записи зала не должны задерживать отметку счёта добровольца."""
    from ledgerclient.models import LedgerOutbox
    from ledgerclient.service import drain_outbox

    settings.LEDGER_SYNC = False                                # записи копятся в очереди, как при занятом реестре
    v_api, v = join(stage, "volunteer")                         # первая сессия — на экране
    s_api, s = join(stage, "spectator")
    call = {"on_call": True, "screen_share": False, "session_seconds": 45}
    t_s = check(s_api, s["recipient"], call).json()             # зритель успел раньше
    t_v = check(v_api, v["recipient"], call).json()
    operator.post(f"/api/stage/{stage.code}/trusted", {"decision": "decline"}, format="json")

    rows = {r.payload.get("transfer_hash") or r.payload["account_hash"]: r.priority
            for r in LedgerOutbox.objects.filter(status="pending")}
    assert rows[hashing.transfer_hash(t_v["transfer_id"])] == 1
    assert rows[hashing.account_hash(v["recipient"])] == 1
    assert rows[hashing.transfer_hash(t_s["transfer_id"])] == 0

    assert drain_outbox() == 4
    written = [c for c in ledger.calls if c[0] in ("warning", "flag")]
    assert [c[0] for c in written] == ["warning", "warning", "flag", "warning"]
    assert written[-1][2] == hashing.transfer_hash(t_s["transfer_id"])     # запись зрителя — последней
    assert written[0][2] == written[1][2] == hashing.transfer_hash(t_v["transfer_id"])


def test_priority_keeps_order_within_one_transfer(stage, operator, ledger, settings):
    """Сессию вывели на экран посреди перевода: её более ранние записи поднимаются вместе с новыми."""
    from ledgerclient.models import LedgerOutbox
    from ledgerclient.service import drain_outbox

    settings.LEDGER_SYNC = False
    join(stage, "first")
    api, body = join(stage, "second")
    t = check(api, body["recipient"], {"on_call": True, "screen_share": False, "session_seconds": 45}).json()
    assert LedgerOutbox.objects.get(payload__transfer_hash=hashing.transfer_hash(t["transfer_id"])).priority == 0
    operator.post(f"/api/stage/{stage.code}/pin", {"session_id": body["session_id"]}, format="json")
    api.post("/api/transfers/confirm", {"transfer_id": t["transfer_id"], "decision": "cancel"}, format="json")
    rows = list(LedgerOutbox.objects.filter(payload__transfer_hash=hashing.transfer_hash(t["transfer_id"])).order_by("id"))
    assert [r.priority for r in rows] == [1, 1]
    drain_outbox()
    entries = ledger.warnings[hashing.transfer_hash(t["transfer_id"])]["entries"]
    assert [e["timestamp"] for e in entries] == sorted(e["timestamp"] for e in entries)
    assert len(entries) == 2


def test_session_balance_ignores_later_use_of_original_heroes(stage, ledger, gulnara):
    """Репетиция в обычном приложении на исходной Гульнаре не меняет баланс добровольца."""
    from bank.demo import FRIEND_ACCOUNT, GULNARA_ACCOUNT

    r = gulnara.post("/api/transfers/check", {"recipient_account": FRIEND_ACCOUNT, "amount": "20000",
                                              "signals": {"on_call": False, "screen_share": False,
                                                          "session_seconds": 80}}, format="json").json()
    assert r["action"] == "allow"
    gulnara.post("/api/transfers/confirm", {"transfer_id": r["transfer_id"], "decision": "confirm"}, format="json")
    assert Account.objects.get(number=GULNARA_ACCOUNT).balance == 2_280_000
    _, body = join(stage)
    assert body["client"]["account"]["balance"] == "2300000.00"
    # и перевод знакомой в историю копии не попал
    session = DemoSession.objects.get(id=body["session_id"])
    assert not Transfer.objects.filter(sender_account__owner=session.client_id, amount=20000,
                                       created_at__gte=r["created_at"]).exists()


def test_full_stage_ends_idle_sessions_before_active(stage, ledger, monkeypatch):
    monkeypatch.setattr(services, "MAX_SESSIONS_PER_STAGE", 3)
    _, screen = join(stage, "screen")
    volunteer_api, volunteer = join(stage, "volunteer")         # вошёл раньше зрителя, но уже переводит
    _, idle = join(stage, "viewer")
    assert check(volunteer_api, volunteer["recipient"]).status_code == 200
    join(stage, "late")
    ids = set(DemoSession.objects.filter(stage=stage).values_list("id", flat=True))
    assert volunteer["session_id"] in ids and screen["session_id"] in ids
    assert idle["session_id"] not in ids                        # первым завершён тот, кто только смотрит


def test_second_act_ignores_other_bank_b_senders(stage, operator, ledger):
    """Второй акт — только перевод Айдоса: чужой входящий из Банка Б не выдаёт себя за второй акт."""
    _, body = join(stage)
    session = DemoSession.objects.get(id=body["session_id"])
    other = Account.objects.filter(bank__code="B").exclude(number="KZ55SBB0000000000034").first()
    Transfer.objects.create(sender_account=other, recipient_account=session.scam_account, amount=1000,
                            status="completed", created_at=timezone.now())
    assert services.second_act_transfer(session) is None


def test_one_ledger_drainer_per_process(monkeypatch):
    from ledgerclient import service as ledger_service

    started = []

    class FakeThread:
        def __init__(self, target, daemon):
            started.append(target)

        def start(self):
            pass

    monkeypatch.setattr(ledger_service.threading, "Thread", FakeThread)
    for _ in range(5):                                           # пять записей подряд — один поток
        ledger_service._kick_drainer()
    assert len(started) == 1
    ledger_service._drainer_lock.release()


def test_ledger_drainer_picks_up_late_record(db, monkeypatch):
    from ledgerclient import service as ledger_service

    calls = []

    def fake_drain(retries=1):
        calls.append(retries)
        if len(calls) == 1:
            ledger_service._drain_wanted.set()                    # запись пришла, пока поток заканчивал

    class FakeConnection:
        def close(self):
            pass

    monkeypatch.setattr(ledger_service, "drain_outbox", fake_drain)
    monkeypatch.setattr(ledger_service, "connection", FakeConnection())
    assert ledger_service._drainer_lock.acquire(blocking=False)
    ledger_service._drain_in_thread()
    assert len(calls) == 2
    assert not ledger_service._drainer_lock.locked()


def test_health_kicks_stuck_ledger_queue(stage, operator, ledger, settings, monkeypatch):
    """Реестр снова отвечает, а записи со времени сбоя висят в очереди: проверка готовности запускает разбор."""
    from ledgerclient import service as ledger_service
    from ledgerclient.models import LedgerOutbox

    api, body = join(stage)
    check(api, body["recipient"])
    LedgerOutbox.objects.update(status="pending")
    kicked = []
    monkeypatch.setattr(ledger_service, "_kick_drainer", lambda: kicked.append(1))
    settings.LEDGER_SYNC = False
    item = next(c for c in operator.get("/api/stage/health").json()["checks"] if c["id"] == "ledger")
    assert item["status"] == "warn" and "разбор запущен" in item["detail"] and kicked


def test_phone_reports_real_call(stage, operator, ledger, django_capture_on_commit_callbacks):
    """Приложение для Android само сообщает о звонке: пульт и экран видят это без кнопки ведущего."""
    api, body = join(stage)
    pinned = operator.get(f"/api/stage/{stage.code}").json()["pinned"]
    assert pinned["device"] == {"native": False, "on_call": False, "since": None}   # браузер ничего не сообщает

    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        r = api.post("/api/demo/signals", {"on_call": True}, format="json")
    assert r.status_code == 200 and r.json()["device_call"] is True
    assert callbacks                                                     # пульт и экран получают новое состояние
    device = operator.get(f"/api/stage/{stage.code}").json()["pinned"]["device"]
    assert device["native"] and device["on_call"] and device["since"]

    # повтор того же значения ничего не пишет и не рассылает
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        api.post("/api/demo/signals", {"on_call": True}, format="json")
    assert not callbacks

    api.post("/api/demo/signals", {"on_call": False}, format="json")
    state = operator.get(f"/api/stage/{stage.code}").json()
    assert state["pinned"]["device"] == {"native": True, "on_call": False, "since": None}
    assert state["sessions"][0]["device_native"] is True
    assert state["pinned"]["on_call"] is False                           # кнопка пульта — отдельный сигнал


def test_device_signals_need_demo_session(stage, ledger, gulnara):
    assert gulnara.post("/api/demo/signals", {"on_call": True}, format="json").status_code == 404
    assert APIClient().post("/api/demo/signals", {"on_call": True}, format="json").status_code in (401, 403)
    join_api, _ = join(stage)
    assert join_api.post("/api/demo/signals", {"on_call": "да"}, format="json").status_code == 400


def test_screen_waits_for_transfer_not_copied_history(stage, operator, ledger):
    """До начала перевода экран сцены пуст: скопированная история Гульнары (перевод Данияру и др.) не показывается."""
    api, body = join(stage)
    pinned = operator.get(f"/api/stage/{stage.code}").json()["pinned"]
    assert pinned["transfer"] is None and pinned["ledger"]["records"] == []
    check(api, body["recipient"])
    pinned = operator.get(f"/api/stage/{stage.code}").json()["pinned"]
    assert pinned["transfer"]["recipient"]["account"] == body["recipient"]


# --------------------------------------------------------------------------- зеркало экрана добровольца
@pytest.fixture
def layer(settings):
    settings.CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    from channels import layers

    layers.channel_layers.backends.clear()
    yield get_channel_layer()
    layers.channel_layers.backends.clear()


def listen(layer, group) -> str:
    ch = async_to_sync(layer.new_channel)()
    async_to_sync(layer.group_add)(group, ch)
    return ch


def session_consumer(session, client):
    """Обработчик WebSocket телефона без сети: состояние как после входа по токену."""
    from stage.consumers import SessionConsumer

    c = SessionConsumer()
    c.group = services.session_group(session.id)
    c.session_id, c.stage_id = session.id, session.stage_id
    c.mirror_client = session.client_id == client.id
    return c


def test_pin_switches_mirror_between_phones(stage, operator, ledger, layer, django_capture_on_commit_callbacks):
    _, first = join(stage, "a")
    _, second = join(stage, "b")
    first_ch = listen(layer, services.session_group(first["session_id"]))
    second_ch = listen(layer, services.session_group(second["session_id"]))
    assert services.mirror_on(first["session_id"]) and not services.mirror_on(second["session_id"])

    with django_capture_on_commit_callbacks(execute=True):
        operator.post(f"/api/stage/{stage.code}/pin", {"session_id": second["session_id"]}, format="json")
    assert {"type": "mirror", "on": False} in [m["payload"] for m in drain(layer, first_ch)]
    assert {"type": "mirror", "on": True} in [m["payload"] for m in drain(layer, second_ch)]
    assert services.mirror_on(second["session_id"]) and not services.mirror_on(first["session_id"])


def test_mirror_reaches_stage_only_from_volunteer_on_screen(stage, operator, ledger, layer):
    _, first = join(stage, "a")
    _, second = join(stage, "b")
    stage_ch = listen(layer, services.mirror_group(stage.id))
    console_ch = listen(layer, services.stage_group(stage.id))   # пульт и телефон ведущего зеркало не получают
    one = DemoSession.objects.get(id=first["session_id"])
    two = DemoSession.objects.get(id=second["session_id"])
    events = [{"type": 4, "timestamp": 1, "data": {"width": 412, "height": 915}}]

    session_consumer(one, one.client).after_auth({"type": "mirror", "events": events})
    got = [m["payload"] for m in drain(layer, stage_ch)]
    assert got == [{"type": "mirror", "session_id": one.id, "events": events}]
    assert drain(layer, console_ch) == []

    # не на экране, доверенное лицо, слишком большая пачка, мусор — до экрана сцены не доходят
    session_consumer(two, two.client).after_auth({"type": "mirror", "events": events})
    session_consumer(one, one.trusted).after_auth({"type": "mirror", "events": events})
    session_consumer(one, one.client).after_auth(
        {"type": "mirror", "events": events * (services.MIRROR_MAX_EVENTS + 1)})
    session_consumer(one, one.client).after_auth({"type": "mirror", "events": "x"})
    assert drain(layer, stage_ch) == []


def test_stage_screen_asks_phone_for_full_frame(stage, ledger, layer):
    _, body = join(stage)
    phone_ch = listen(layer, services.session_group(body["session_id"]))
    services.request_mirror_snapshot(stage.id)
    assert [m["payload"] for m in drain(layer, phone_ch)] == [{"type": "mirror-refresh"}]


def test_call_on_stage_blocks_confirmation_until_hang_up(stage, operator, ledger):
    """Звонок с пульта (или от нативного модуля) — сервер сам не даёт подтвердить, даже если браузер молчит."""
    api, body = join(stage)
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    res = check(api, body["recipient"]).json()
    assert res["blockers"][0]["code"] == "call_active" and res["can_confirm"] is False
    r = api.post("/api/transfers/confirm", {"transfer_id": res["transfer_id"]}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "call_active"

    operator.post(f"/api/stage/{stage.code}/call", {"on_call": False}, format="json")
    state = api.get(f"/api/transfers/{res['transfer_id']}").json()
    assert "call_active" not in [b["code"] for b in state["blockers"]]     # дальше — пауза и доверенное лицо
    # другие сессии звонок не задевает
    other, other_body = join(stage, "other")
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    res2 = check(other, other_body["recipient"]).json()
    assert "call_active" not in [b["code"] for b in res2["blockers"]]


# --------------------------------------------------------------------------- квитанция для жюри
def test_proof_matches_ledger_and_shows_forgery(stage, operator, ledger):
    from ledgerclient.models import WarningEvidence

    api, body = join(stage)
    res = check(api, body["recipient"]).json()
    t_hash = hashing.transfer_hash(res["transfer_id"])
    r = APIClient().get(f"/api/demo/proof/{t_hash}")          # без токена: квитанцию открывает зал
    assert r.status_code == 200, r.content
    p = r.json()
    assert p["verified"] is True and p["ledger"]["status"] == "ok"
    assert p["entries"][0]["response"] == "WARNING_SHOWN" and p["entries"][0]["in_ledger"]
    assert p["warning"]["risk_score"] == res["risk"]["score"]
    assert p["tamper"]["matches"] is False and p["tamper"]["now"] != p["tamper"]["was"]

    # банк «подправил» предупреждение задним числом — квитанция это видит
    ev = WarningEvidence.objects.get(transfer_hash=t_hash)
    ev.warning = {**ev.warning, "risk_score": 5}
    ev.save(update_fields=["warning"])
    p = APIClient().get(f"/api/demo/proof/{t_hash}").json()
    assert p["verified"] is False and p["warning_matches"] is False


def test_proof_only_for_demo_sessions(stage, ledger, gulnara):
    r = gulnara.post("/api/transfers/check", {"recipient_account": DROP_ACCOUNT, "amount": "1500000",
                                               "signals": {"on_call": True, "screen_share": False,
                                                           "session_seconds": 45}}, format="json")
    t_hash = hashing.transfer_hash(r.json()["transfer_id"])
    assert APIClient().get(f"/api/demo/proof/{t_hash}").status_code == 404     # настоящий клиент — не для зала
    assert APIClient().get("/api/demo/proof/abc").status_code == 404


def test_proof_when_ledger_is_down(stage, ledger):
    api, body = join(stage)
    res = check(api, body["recipient"]).json()
    ledger.down = True
    p = APIClient().get(f"/api/demo/proof/{hashing.transfer_hash(res['transfer_id'])}").json()
    assert p["ledger"]["status"] == "unavailable" and p["verified"] is False


def test_volunteer_cannot_remove_son_instantly(stage, ledger):
    """В копии сценария сын привязан давно: отвязка ждёт сутки, переводы по-прежнему проверяет он."""
    api, body = join(stage)
    r = api.delete("/api/trusted/contact")
    assert r.status_code in (200, 204), r.content
    contact = api.get("/api/me").json()["trusted_contact"]
    assert contact is not None and contact["pending"]["action"] == "remove"


def test_public_url_is_set_at_runtime(stage, operator, settings):
    """Адрес туннеля меняется при каждом запуске — он задаётся с пульта, без перезапуска сервера."""
    settings.STAGE_PUBLIC_URL = "https://from-env.example"
    code = operator.get("/api/stage/current").json()["code"]
    assert operator.get(f"/api/stage/{code}").json()["public_url"] == "https://from-env.example"
    r = operator.post(f"/api/stage/{code}/settings", {"public_url": "https://abc.trycloudflare.com/"}, format="json")
    assert r.status_code == 200 and r.json()["public_url"] == "https://abc.trycloudflare.com"
    assert operator.post(f"/api/stage/{code}/settings", {"lang": "kz"}, format="json").json()["public_url"] \
        == "https://abc.trycloudflare.com"                       # смена языка адрес не трогает
    assert operator.post(f"/api/stage/{code}/settings", {"public_url": "не адрес"}, format="json").status_code == 400
    r = operator.post(f"/api/stage/{code}/settings", {"public_url": ""}, format="json")
    assert r.json()["public_url"] == "https://from-env.example"  # пусто — снова адрес из окружения


def test_bank_cabinet_shows_only_real_events(stage, operator, ledger):
    """Кабинет банка: лента, счётчики и помеченные счета — из настоящих событий; сброс демо всё обнуляет."""
    url = f"/api/stage/{stage.code}/bank"
    assert APIClient().get(url).status_code == 403                       # только с ключом ведущего
    empty = operator.get(url).json()
    assert empty["feed"] == [] and empty["accounts"] == []
    assert empty["counters"] == {"checked": 0, "stopped": 0, "paused": 0, "passed": 0, "saved": "0", "sessions": 0}

    api, body = join(stage)
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    tid = check(api, body["recipient"]).json()["transfer_id"]
    api.post("/api/assistant/message", {"transfer_id": tid}, format="json")
    api.post("/api/assistant/message", {"transfer_id": tid, "text": "Да, звонят из банка"}, format="json")
    paused = operator.get(url).json()
    assert paused["counters"] | {"saved": 0} == {"checked": 1, "stopped": 0, "paused": 1, "passed": 0, "saved": 0,
                                                 "sessions": 1}
    row = paused["feed"][0]
    assert row["act"] == 1 and row["on_screen"] and row["status"] == "cooldown" and row["bank"] == "Банк А"
    assert row["client"] == "Гульнара С." and row["risk"]["level"] == "high" and len(row["reasons"]) == 3
    assert row["client_reply"] == "Да, звонят из банка" and row["trusted"]["status"] == "pending"
    assert HEX64.match(row["proof"]) and paused["accounts"] == []

    operator.post(f"/api/stage/{stage.code}/trusted", {"decision": "decline"}, format="json")
    operator.post(f"/api/stage/{stage.code}/second-act")
    done = operator.get(url).json()
    assert done["counters"]["checked"] == 2 and done["counters"]["stopped"] == 1
    assert done["counters"]["saved"] == "1500000.00" and done["counters"]["paused"] == 1    # второй акт — на паузе
    assert [r["act"] for r in done["feed"]] == [2, 1] and done["feed"][0]["bank"] == "Банк Б"
    assert done["feed"][1]["trusted"]["status"] == "declined"
    account = done["accounts"][0]
    assert "•" in account["account"] and body["recipient"] not in str(done)     # номер счёта — только маской
    assert [m["bank"] for m in account["marks"]] == ["Банк А"] and account["marks"][0]["status"] == "done"
    assert [s["bank"] for s in account["seen_by"]] == ["Банк Б"] and account["stopped"] == 1

    operator.post(f"/api/stage/{stage.code}/reset")
    assert operator.get(url).json() == empty


def test_view_and_sound_are_switched_from_console(stage, operator):
    state = operator.get(f"/api/stage/{stage.code}").json()
    assert state["view"] == "scene" and state["sound"] is True
    r = operator.post(f"/api/stage/{stage.code}/settings", {"view": "bank", "sound": False}, format="json")
    assert r.json()["view"] == "bank" and r.json()["sound"] is False and r.json()["lang"] == "ru"
    assert operator.post(f"/api/stage/{stage.code}/settings", {"view": "tv"}, format="json").status_code == 400
