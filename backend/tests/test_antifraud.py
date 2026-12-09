"""B7. Адаптер Антифрод-центра: интерфейс и тестовая заглушка, которая ничего не выдумывает."""
import pytest
from rest_framework.test import APIClient

from features import antifraud
from flags import services as flags
from stage.models import Stage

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


class _BankAdapter:
    """Как выглядел бы адаптер банка: тот же интерфейс, свой ответ."""
    name = "bank_gateway"
    connected = True

    def check_recipient(self, account_number, lang="ru"):
        return antifraud.CenterMark(status=antifraud.CLEAR, source=self.name, connected=True, note="")

    def report_attempt(self, transfer_id, account_number, lang="ru"):
        return antifraud.ReportReceipt(sent=True, source=self.name, note="")


def test_stub_never_invents_a_mark():
    stub = antifraud.adapter()
    assert stub.name == "test_stub" and stub.connected is False
    for number in ("KZ11SBA0000000007777", "", "что угодно"):
        mark = stub.check_recipient(number)
        assert mark.status == antifraud.NOT_CONNECTED and mark.connected is False
        assert mark.note == "нужен доступ банка"
    assert stub.check_recipient("x", "kz").note == "банктің қолжетімділігі қажет"
    receipt = stub.report_attempt("t", "x")
    assert receipt.sent is False and receipt.note == "нужен доступ банка"


def test_bank_can_plug_in_its_own_adapter(settings):
    settings.SABYR = {**settings.SABYR, "ANTIFRAUD_ADAPTER": f"{__name__}._BankAdapter"}
    assert antifraud.adapter().name == "bank_gateway"
    assert antifraud.summary() == {"adapter": "bank_gateway", "connected": True, "note": ""}
    assert antifraud.recipient_mark("KZ11")["status"] == "clear"


def test_cabinet_shows_the_place_for_the_centre_mark(stage, operator, ledger):
    api, body = join(stage)
    operator.post(f"/api/stage/{stage.code}/call", {"on_call": True}, format="json")
    check(api, body["recipient"])
    operator.post(f"/api/stage/{stage.code}/trusted", {"decision": "decline"}, format="json")

    data = operator.get(f"/api/stage/{stage.code}/bank").json()
    assert "antifraud" not in data and "account_marks" not in data   # флаг выключен

    flags.set_flag("antifraud_adapter", True)
    data = operator.get(f"/api/stage/{stage.code}/bank").json()
    assert data["antifraud"] == {"adapter": "test_stub", "connected": False, "note": "нужен доступ банка"}
    assert data["accounts"], "после отказа доверенного лица счёт помечен"
    for a in data["accounts"]:
        assert data["account_marks"][a["hash"]] == {"status": "not_connected", "source": "test_stub",
                                                    "connected": False, "note": "нужен доступ банка"}
