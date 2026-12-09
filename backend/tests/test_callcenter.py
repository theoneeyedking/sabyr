"""B3: баннер «Банк вам сейчас не звонит» — ответ колл-центра для приложения (флаг call_banner)."""
import pytest
from rest_framework.test import APIClient

from bank.models import Client
from flags import services as flags
from stage.models import Stage

from .test_stage import join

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
    api, _ = join(stage)
    assert api.get("/api/callcenter/status").status_code == 404
    assert "callcenter" not in operator.get(f"/api/stage/{stage.code}").json()


def test_operator_answers_for_call_center(stage, operator, ledger):
    flags.set_flag("call_banner", True)
    api, _ = join(stage)
    assert api.get("/api/callcenter/status").json() == {"bank_calling": False, "source": "stage_control"}
    state = operator.post(f"/api/stage/{stage.code}/callcenter", {"bank_calling": True}, format="json").json()
    assert state["callcenter"] == {"bank_calling": True, "source": "stage_control"}
    assert api.get("/api/callcenter/status").json()["bank_calling"] is True
    assert APIClient().post(f"/api/stage/{stage.code}/callcenter", {"bank_calling": False}, format="json").status_code == 403
    assert APIClient().get("/api/callcenter/status").status_code in (401, 403)


def test_ordinary_client_has_no_source(stage, client_api=None):
    """Вне живого демо источник не подключён — приложение баннер не показывает."""
    flags.set_flag("call_banner", True)
    person = Client.objects.filter(is_demo=True).first()
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Token {person.api_token}")
    assert api.get("/api/callcenter/status").json() == {"bank_calling": False, "source": "not_connected"}
