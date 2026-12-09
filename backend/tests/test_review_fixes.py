"""Правки по ревью блока E и D1: границы новых функций, которые нашёл проверяющий."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from bank.models import Transfer
from features.models import Heartbeat, ShadowDecision
from flags import services as flags
from ledgerclient.models import KnownFlag, WarningEvidence
from stage.models import DemoSession, Stage

from .test_stage import check, join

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


def test_shadow_transfer_carries_no_score_or_reasons(stage, operator, ledger):
    flags.set_flag("shadow_mode", True)
    api, body = join(stage)
    operator.post(f"/api/stage/{stage.code}/shadow", {"on": True}, format="json")
    t = check(api, body["recipient"]).json()
    assert t["risk"]["score"] == 0 and t["risk"]["reasons"] == []        # в истории и на зеркале — обычный перевод
    transfer = Transfer.objects.get(id=t["transfer_id"])
    assert transfer.risk_score == 0 and transfer.reasons == []
    assert ShadowDecision.objects.get(transfer=transfer).score >= 70     # настоящая оценка — только в журнале


def test_shadow_and_fake_shop_do_not_overwrite_each_other(stage, operator, ledger):
    flags.set_flag("shadow_mode", True)
    flags.set_flag("fake_shop", True)
    join(stage)
    assert operator.post(f"/api/stage/{stage.code}/shadow", {"on": True}, format="json").status_code == 200
    r = operator.post(f"/api/stage/{stage.code}/scenario", {"kind": "fake_shop"}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "scenario_active"
    assert operator.get(f"/api/stage/{stage.code}").json()["shadow"]["on"] is True
    operator.post(f"/api/stage/{stage.code}/shadow", {"on": False}, format="json")
    assert operator.post(f"/api/stage/{stage.code}/scenario", {"kind": "fake_shop"}, format="json").status_code == 200
    r = operator.post(f"/api/stage/{stage.code}/shadow", {"on": True}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "scenario_active"


def test_shadow_applies_only_to_the_session_on_screen(stage, operator, ledger):
    flags.set_flag("shadow_mode", True)
    api, body = join(stage, "a")
    operator.post(f"/api/stage/{stage.code}/shadow", {"on": True}, format="json")
    _, other = join(stage, "b")
    operator.post(f"/api/stage/{stage.code}/pin", {"session_id": other["session_id"]}, format="json")
    assert DemoSession.objects.get(id=other["session_id"]).stage.pinned_id == other["session_id"]
    assert check(api, body["recipient"]).json()["risk"]["level"] == "high"   # сняли с экрана — защита вернулась


def test_safe_pause_alone_does_not_flag_the_recipient(stage, ledger):
    flags.set_flag("safe", True)
    api, _ = join(stage)
    session = DemoSession.objects.get()
    son = session.trusted.main_account
    api.put("/api/safe", {"amount": str(int(session.client.main_account.balance))}, format="json")
    body = api.post("/api/transfers/check", {"recipient_account": son.number, "amount": "1000", "signals": CALM},
                    format="json").json()
    assert body["risk"]["level"] == "high" and body["risk"]["reasons"][0]["code"] == "SAFE"
    api.post("/api/transfers/confirm", {"transfer_id": body["transfer_id"], "decision": "cancel"}, format="json")
    assert api.post("/api/transfers/report", {"transfer_id": body["transfer_id"]}, format="json").status_code == 200
    assert not KnownFlag.objects.filter(account=son).exists()            # сейф остановил — о получателе это ничего не говорит


def test_demo_viewer_reports_a_shared_account_without_flagging_it(stage, ledger):
    flags.set_flag("report_scam", True)
    api, _ = join(stage)
    session = DemoSession.objects.get()
    son = session.trusted.main_account
    r = api.post("/api/transfers/check", {"recipient_account": son.number, "amount": "100", "signals": CALM}, format="json")
    tid = r.json()["transfer_id"]
    Transfer.objects.filter(id=tid).update(status=Transfer.Status.CONFIRMED, completed_at=timezone.now())
    r = api.post(f"/api/transfers/{tid}/scammed")
    assert r.status_code == 200 and r.json()["account_marked"] is False    # сообщение и черновик есть
    assert APIClient().get(r.json()["statement_url"]).status_code == 200
    assert not KnownFlag.objects.filter(account=son).exists()             # общий счёт зала в реестр не попал
    assert not WarningEvidence.objects.filter(transfer_id=tid).exists()


def test_tunnel_watch_heartbeat_and_readiness_row(stage, operator, ledger):
    assert APIClient().post("/api/stage/heartbeat", {"name": "tunnel"}, format="json").status_code == 403
    ids = lambda: {c["id"]: c for c in operator.get("/api/stage/health").json()["checks"]}   # noqa: E731
    assert "tunnel_watch" not in ids()                                   # публичного адреса нет — строки нет
    stage.public_url = "https://example.trycloudflare.com"
    stage.save(update_fields=["public_url"])
    assert ids()["tunnel_watch"]["status"] == "warn"                     # адрес есть, сторож не запущен
    r = operator.post("/api/stage/heartbeat", {"name": "tunnel", "detail": {"ok": True, "restarts": 1}}, format="json")
    assert r.status_code == 200
    row = ids()["tunnel_watch"]
    assert row["status"] == "ok" and "перезапусков: 1" in row["detail"]
    # времена репетиций режиссёра хранятся такими же отметками и читаются по началу имени
    operator.post("/api/stage/heartbeat", {"name": "rehearsal-1", "detail": {"total": 290}}, format="json")
    assert APIClient().get("/api/stage/heartbeat?prefix=rehearsal").status_code == 403
    got = operator.get("/api/stage/heartbeat?prefix=rehearsal").json()["rows"]
    assert [r["name"] for r in got] == ["rehearsal-1"] and got[0]["detail"]["total"] == 290
    Heartbeat.objects.filter(name="tunnel").update(at=timezone.now() - timedelta(minutes=5))
    assert ids()["tunnel_watch"]["status"] == "warn"                     # давно не отмечался
