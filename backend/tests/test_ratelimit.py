"""D3. Лимит запросов: телефон, тяжёлые ручки, адрес без токена, подбор ключа ведущего."""
import pytest
from rest_framework.test import APIClient

from sabyr import ratelimit
from stage.models import Stage

from .test_stage import join

pytestmark = pytest.mark.django_db
KEY = "test-stage-key-0123456789"


@pytest.fixture
def counters(monkeypatch, settings):
    """Счётчики в памяти вместо Redis: тесты в сеть не ходят."""
    seen = {}

    def hit(key, limit):
        seen[key] = seen.get(key, 0) + 1
        return seen[key] > limit

    monkeypatch.setattr(ratelimit, "hit", hit)
    settings.STAGE_KEY = KEY
    settings.RATE_LIMIT = {"token": 5, "heavy": 2, "address": 4, "bad_key": 3}
    return seen


def test_no_redis_means_no_limit(settings):
    settings.RATE_LIMIT = {"token": 1, "heavy": 1, "address": 1, "bad_key": 1}
    settings.REDIS_URL = ""
    for _ in range(5):
        assert APIClient().get("/api/flags").status_code == 200


def test_anonymous_address_limit_and_health_is_free(counters):
    api = APIClient()
    codes = [api.get("/api/flags").status_code for _ in range(6)]
    assert codes == [200, 200, 200, 200, 429, 429]
    r = api.get("/api/flags")
    assert r.json()["error"]["code"] == "too_many_requests" and r["Retry-After"] == "60"
    assert api.get("/health").status_code == 200                       # проверка живости не считается
    other = APIClient(HTTP_CF_CONNECTING_IP="203.0.113.7")               # другой адрес — свой счётчик
    assert other.get("/api/flags").status_code == 200


def test_token_and_heavy_limits(counters, ledger):
    stage = Stage.objects.create()
    api, body = join(stage)
    send = lambda: api.post("/api/transfers/check", {"recipient_account": body["recipient"], "amount": "100",   # noqa: E731
                                                     "signals": {"on_call": False, "screen_share": False,
                                                                 "session_seconds": 30}}, format="json")
    assert [send().status_code for _ in range(3)] == [200, 200, 429]    # тяжёлая ручка — свой лимит
    assert api.get("/api/me").status_code != 429
    codes = [api.get("/api/me").status_code for _ in range(4)]
    assert codes[-1] == 429                                              # общий лимит телефона


def test_operator_is_not_limited_and_key_cannot_be_bruteforced(counters):
    Stage.objects.create()
    good = APIClient(HTTP_X_STAGE_KEY=KEY)
    assert all(good.get("/api/stage/current").status_code == 200 for _ in range(12))
    bad = APIClient(HTTP_X_STAGE_KEY="guess")
    codes = [bad.get("/api/stage/current").status_code for _ in range(5)]
    assert codes[:3] == [403, 403, 403] and codes[-1] == 429
