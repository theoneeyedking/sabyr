"""E4. «Меня обманули»: сообщение о состоявшемся переводе, отметка счёта, черновик заявления в PDF."""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from bank.models import Transfer
from features import report_scam
from features.models import ScamReport
from flags import services as flags
from ledgerclient.models import KnownFlag
from stage.models import DemoSession, Stage

from .test_stage import join

pytestmark = pytest.mark.django_db
KEY = "test-stage-key"
CALM = {"on_call": False, "screen_share": False, "session_seconds": 90}


@pytest.fixture
def stage(db, settings):
    settings.STAGE_KEY = KEY
    return Stage.objects.create()


def sent(api, recipient, amount="20000"):
    """Перевод, который клиент довёл до конца (сам подтвердил, несмотря на предупреждение, если оно было)."""
    r = api.post("/api/transfers/check", {"recipient_account": recipient, "amount": amount, "signals": CALM}, format="json")
    assert r.status_code == 200, r.content
    tid = r.json()["transfer_id"]
    Transfer.objects.filter(id=tid).update(status=Transfer.Status.CONFIRMED, completed_at=timezone.now())
    return tid


def test_off_by_default(stage, ledger):
    api, body = join(stage)
    tid = sent(api, body["recipient"])
    assert api.post(f"/api/transfers/{tid}/scammed").status_code == 404
    assert api.get("/api/scam-reports").status_code == 404
    assert APIClient().get("/api/statements/abc").status_code == 404


def test_report_flags_account_and_gives_statement(stage, ledger):
    flags.set_flag("report_scam", True)
    api, body = join(stage)
    tid = sent(api, body["recipient"])
    assert api.get("/api/scam-reports").json() == {"items": [], "available": [tid]}
    r = api.post(f"/api/transfers/{tid}/scammed")
    assert r.status_code == 200, r.content
    data = r.json()
    assert data["transfer_id"] == tid and data["reported_at"]
    account = DemoSession.objects.get().scam_account
    assert KnownFlag.objects.filter(account=account).count() == 1
    assert api.get(f"/api/transfers/{tid}").json()["fraud_reported"] is True

    # повтор — та же запись, второй отметки нет
    again = api.post(f"/api/transfers/{tid}/scammed").json()
    assert again["reported_at"] == data["reported_at"]
    assert ScamReport.objects.count() == 1 and KnownFlag.objects.filter(account=account).count() == 1
    listing = api.get("/api/scam-reports").json()
    assert [x["transfer_id"] for x in listing["items"]] == [tid] and tid not in listing["available"]

    # черновик открывается по ссылке без токена клиента — на двух языках, это настоящий PDF
    for suffix in ("", "?lang=kz"):
        pdf = APIClient().get(data["statement_url"] + suffix)
        assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
        assert pdf.content[:5] == b"%PDF-" and len(pdf.content) > 5000
        assert pdf["Cache-Control"] == "no-store"


def test_statement_link_is_signed_and_expires(stage, ledger, monkeypatch):
    flags.set_flag("report_scam", True)
    api, body = join(stage)
    url = api.post(f"/api/transfers/{sent(api, body['recipient'])}/scammed").json()["statement_url"]
    assert APIClient().get(url[:-3] + "abc").status_code == 404
    monkeypatch.setattr(report_scam, "LINK_SECONDS", -1)
    r = APIClient().get(url)
    assert r.status_code == 404 and r.json()["error"]["code"] == "link_expired"


def test_only_own_confirmed_recent_transfer(stage, ledger):
    flags.set_flag("report_scam", True)
    api, body = join(stage)
    other, _ = join(stage)
    tid = sent(api, body["recipient"])
    assert other.post(f"/api/transfers/{tid}/scammed").status_code == 404           # чужой перевод

    r = api.post("/api/transfers/check", {"recipient_account": body["recipient"], "amount": "20000", "signals": CALM},
                 format="json")
    pending = r.json()["transfer_id"]
    r = api.post(f"/api/transfers/{pending}/scammed")                                # деньги ещё не ушли
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_confirmed"

    Transfer.objects.filter(id=tid).update(completed_at=timezone.now() - timedelta(days=31))
    r = api.post(f"/api/transfers/{tid}/scammed")
    assert r.status_code == 400 and r.json()["error"]["code"] == "too_old"
    assert ScamReport.objects.count() == 0 and KnownFlag.objects.count() == 0


def test_statement_has_transfer_data(stage, ledger):
    flags.set_flag("report_scam", True)
    api, body = join(stage)
    tid = sent(api, body["recipient"], "45000")
    api.post(f"/api/transfers/{tid}/scammed")
    transfer = Transfer.objects.get(id=tid)
    from fpdf import FPDF  # noqa: F401 — библиотека должна быть в образе

    for lang in ("ru", "kz"):
        assert report_scam.statement_pdf(transfer, lang)[:5] == b"%PDF-"
    assert report_scam._money(transfer.amount) == "45 000 ₸"


def test_seeded_demo_history_cannot_be_reported(stage, ledger):
    """Получатели заготовленной истории общие для всех сессий зала — их отметка пережила бы сессию."""
    flags.set_flag("report_scam", True)
    api, _ = join(stage)
    session = DemoSession.objects.get()
    seeded = Transfer.objects.filter(sender_account__owner=session.client, status=Transfer.Status.CONFIRMED).order_by("-created_at").first()
    assert seeded is not None and seeded.created_at < session.created_at
    r = api.post(f"/api/transfers/{seeded.id}/scammed")
    assert r.status_code == 400 and r.json()["error"]["code"] == "seeded_history"
    assert api.get("/api/scam-reports").json()["available"] == []
    assert KnownFlag.objects.count() == 0
