"""Флаги функций: по умолчанию всё выключено, переключает только ведущий, приложению видны только клиентские."""
import pytest
from rest_framework.test import APIClient

from flags import registry, services
from flags.models import FeatureFlag

pytestmark = pytest.mark.django_db
KEY = "test-stage-key"


@pytest.fixture
def test_flags(monkeypatch, settings):
    settings.STAGE_KEY = KEY
    # два тестовых флага поверх настоящих: остальной код читает свои флаги как обычно
    flags = registry.FLAGS + (registry.Flag("t_client", "Клиентский", "виден приложению", client=True),
                              registry.Flag("t_bank", "Банковский", "только пульт"))
    monkeypatch.setattr(registry, "FLAGS", flags)
    monkeypatch.setattr(registry, "BY_KEY", {f.key: f for f in flags})
    monkeypatch.setattr(services, "BY_KEY", registry.BY_KEY)


def test_everything_is_off_by_default(test_flags):
    assert not any(services.values().values()) and {"t_client", "t_bank"} <= set(services.values())
    assert not services.enabled("t_client")
    assert FeatureFlag.objects.count() == 0


def test_unknown_flag_is_an_error(test_flags):
    with pytest.raises(KeyError):
        services.enabled("typo")


def test_operator_toggles_and_app_sees_only_client_flags(test_flags):
    api = APIClient()
    assert api.get("/api/stage/flags").status_code == 403
    assert api.post("/api/stage/flags", {"key": "t_client", "enabled": True}, format="json").status_code == 403

    r = api.post("/api/stage/flags", {"key": "t_client", "enabled": True}, format="json", HTTP_X_STAGE_KEY=KEY)
    assert r.status_code == 200
    assert [f["key"] for f in r.json()["flags"] if f["enabled"]] == ["t_client"]
    assert services.enabled("t_client")

    api.post("/api/stage/flags", {"key": "t_bank", "enabled": True}, format="json", HTTP_X_STAGE_KEY=KEY)
    seen = api.get("/api/flags").json()["flags"]
    assert seen["t_client"] is True and "t_bank" not in seen   # банковский флаг приложению не виден

    assert api.post("/api/stage/flags", {"key": "typo", "enabled": True}, format="json",
                    HTTP_X_STAGE_KEY=KEY).status_code == 404
    assert api.post("/api/stage/flags", {"enabled": True}, format="json", HTTP_X_STAGE_KEY=KEY).status_code == 400

    r = api.post("/api/stage/flags", {"all": True, "enabled": False}, format="json", HTTP_X_STAGE_KEY=KEY)
    assert not any(f["enabled"] for f in r.json()["flags"])


def test_stage_state_carries_flags(test_flags):
    api = APIClient()
    services.set_flag("t_bank", True)
    state = api.get("/api/stage/current", HTTP_X_STAGE_KEY=KEY).json()
    assert state["flags"]["t_bank"] is True and state["flags"]["t_client"] is False


def test_flag_registered_late_is_visible(monkeypatch, settings):
    """Флаг, зарегистрированный после импорта сервисов, виден на пульте (список читается при вызове)."""
    monkeypatch.setattr(registry, "FLAGS", ())
    monkeypatch.setattr(registry, "BY_KEY", {})
    monkeypatch.setattr(services, "BY_KEY", registry.BY_KEY)
    assert services.values() == {}
    registry.register(registry.Flag("t_late", "Поздний", "зарегистрирован позже"))
    assert services.values() == {"t_late": False}
    services.set_all(True)
    assert services.enabled("t_late")
