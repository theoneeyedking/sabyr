"""E6. Голос помощника: ссылки на озвучку реплик, синтез один раз, без сервиса речи кнопки нет."""
import pytest
from rest_framework.test import APIClient

from assistant.models import AssistantMessage
from features import voice
from features.models import SpeechClip
from flags import services as flags
from stage.models import Stage

from .test_stage import check, join

pytestmark = pytest.mark.django_db
MP3 = b"ID3" + b"\x00" * 64


class FakeTTS:
    """Подмена сервиса речи: тесты в сеть не ходят."""
    def __init__(self, up=True):
        self.up, self.calls = up, []

    def get(self, url, timeout=None):
        if not self.up:
            raise voice.requests.ConnectionError()
        return type("R", (), {"status_code": 200})()

    def post(self, url, json=None, timeout=None):
        if not self.up:
            raise voice.requests.ConnectionError()
        self.calls.append(json)
        return type("R", (), {"status_code": 200, "content": MP3, "headers": {"Content-Type": "audio/mpeg"},
                              "raise_for_status": lambda self: None})()


@pytest.fixture
def tts(monkeypatch):
    fake = FakeTTS()
    monkeypatch.setattr(voice.requests, "get", fake.get)
    monkeypatch.setattr(voice.requests, "post", fake.post)
    voice._health.update(at=0.0, ok=False)
    yield fake
    voice._health.update(at=0.0, ok=False)


@pytest.fixture
def dialog(db, settings, ledger):
    """Перевод на паузе с двумя репликами помощника: русской и казахской."""
    settings.STAGE_KEY = "k"
    api, body = join(Stage.objects.create())
    tid = check(api, body["recipient"], {"on_call": True, "screen_share": False, "session_seconds": 30}).json()["transfer_id"]
    AssistantMessage.objects.create(transfer_id=tid, role="assistant", text="Вас кто-то попросил сделать этот перевод?")
    AssistantMessage.objects.create(transfer_id=tid, role="user", text="Да")
    AssistantMessage.objects.create(transfer_id=tid, role="assistant", text="Бұл аударымды сізден кім сұрады?")
    return api, tid


def test_off_by_default(dialog, tts):
    api, tid = dialog
    assert api.get(f"/api/transfers/{tid}/speech").status_code == 404
    assert APIClient().get("/api/speech/abc").status_code == 404


def test_links_and_clip_once(dialog, tts):
    flags.set_flag("assistant_voice", True)
    api, tid = dialog
    data = api.get(f"/api/transfers/{tid}/speech").json()
    assert data["available"] is True and [x["n"] for x in data["items"]] == [0, 1]

    r = APIClient().get(data["items"][0]["url"])                 # ссылка подписана — токен клиента не нужен
    assert r.status_code == 200 and r["Content-Type"] == "audio/mpeg" and r.content == MP3
    assert tts.calls == [{"text": "Вас кто-то попросил сделать этот перевод?", "lang": "ru"}]
    APIClient().get(data["items"][0]["url"])                     # второй раз — из базы
    assert len(tts.calls) == 1 and SpeechClip.objects.count() == 1

    APIClient().get(data["items"][1]["url"])                     # язык — по тексту реплики
    assert tts.calls[-1]["lang"] == "kz"
    assert APIClient().get(data["items"][0]["url"][:-3] + "abc").status_code == 404


def test_foreign_transfer_and_no_service(dialog, tts, settings):
    flags.set_flag("assistant_voice", True)
    api, tid = dialog
    other, _ = join(Stage.objects.get())
    assert other.get(f"/api/transfers/{tid}/speech").status_code == 404
    url = api.get(f"/api/transfers/{tid}/speech").json()["items"][0]["url"]

    tts.up = False
    voice._health.update(at=0.0, ok=False)
    assert api.get(f"/api/transfers/{tid}/speech").json() == {"available": False, "items": []}
    r = APIClient().get(url)
    assert r.status_code == 503 and r.json()["error"]["code"] == "voice_unavailable"
    settings.SABYR = {**settings.SABYR, "TTS_URL": ""}
    assert voice.available() is False


def test_lang_of_text():
    assert voice.lang_of_text("Ақшаны кімге жіберіп жатырсыз?") == "kz"
    assert voice.lang_of_text("Кому вы отправляете деньги?") == "ru"
    assert voice.lang_of_text("Кому вы отправляете деньги?", "kz") == "ru"
