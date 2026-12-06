"""Смена и отвязка доверенного лица — через 24 часа: мошенник не уберёт сына из доверенных за один звонок."""
from datetime import timedelta

from django.utils import timezone

from trusted.models import TrustedContact, TrustedRequest

from .test_thresholds import check, fixed_score  # noqa: F401  (фикстура)


def age_contact(api, days=30):
    TrustedContact.objects.filter(client=api.client_obj).update(created_at=timezone.now() - timedelta(days=days))


def make_due(api):
    TrustedContact.objects.filter(client=api.client_obj).update(pending_at=timezone.now() - timedelta(seconds=1))


def test_change_waits_and_old_contact_keeps_protecting(gulnara, daniyar, aidos, ledger, fixed_score):
    age_contact(gulnara)
    r = gulnara.put("/api/trusted/contact", {"phone": aidos.client_obj.phone, "relation": "friend"}, format="json")
    c = r.json()["contact"]
    assert c["name"] == "Данияр Сейткали"                                  # действует прежний
    assert c["pending"]["action"] == "change" and c["pending"]["name"] == "Айдос Нурланов"
    hours = (timezone.datetime.fromisoformat(c["pending"]["effective_at"]) - timezone.now()).total_seconds() / 3600
    assert 23.9 < hours <= 24

    fixed_score(90)
    body = check(gulnara, "1500000")
    assert TrustedRequest.objects.get(transfer_id=body["transfer_id"]).trusted_id == daniyar.client_obj.id

    make_due(gulnara)
    c = gulnara.get("/api/trusted/contact").json()["contact"]
    assert c["name"] == "Айдос Нурланов" and c["pending"] is None


def test_remove_waits_and_can_be_cancelled(gulnara):
    age_contact(gulnara)
    assert gulnara.delete("/api/trusted/contact").status_code == 204
    c = gulnara.get("/api/me").json()["trusted_contact"]
    assert c["name"] == "Данияр Сейткали" and c["pending"]["action"] == "remove"
    assert gulnara.delete("/api/trusted/contact?cancel=1").status_code == 204
    assert gulnara.get("/api/me").json()["trusted_contact"]["pending"] is None

    gulnara.delete("/api/trusted/contact")
    make_due(gulnara)
    assert gulnara.get("/api/me").json()["trusted_contact"] is None


def test_fresh_binding_can_be_fixed_at_once(aidos, daniyar, gulnara):
    aidos.put("/api/trusted/contact", {"phone": gulnara.client_obj.phone}, format="json")   # ошибся номером
    c = aidos.put("/api/trusted/contact", {"phone": daniyar.client_obj.phone}, format="json").json()["contact"]
    assert c["name"] == "Данияр Сейткали" and c["pending"] is None
