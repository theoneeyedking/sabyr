"""D3. Лимит запросов открытого стенда: адрес из QR виден всему залу и интернету.

Считаем запросы к `/api/` за минуту в Redis:
- по токену клиента (телефон с опросом раз в 2–3 с делает около сотни запросов в минуту — лимит с запасом);
- отдельно — тяжёлые ручки (проверка перевода и помощник: за ними модель и реестр);
- по адресу — запросы без токена (вход по QR, флаги, квитанции). Зал сидит за одним адресом оператора связи,
  поэтому лимит по адресу щедрый: он от скрипта-флуда, а не от зрителей;
- неверный ключ ведущего — отдельный счётчик: подбирать `STAGE_KEY` перебором нельзя.

Запросы с верным ключом ведущего (пульт, экран сцены, кабинет банка) не считаются. Redis недоступен — лимит
молча выключается: защита от флуда не должна сама ронять показ. Выключить совсем — `RATE_LIMIT=0` в `.env`.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import time

from django.conf import settings
from django.http import JsonResponse

log = logging.getLogger(__name__)

WINDOW = 60
HEAVY = ("/api/transfers/check", "/api/assistant/message")
_client = None
_down_until = 0.0


def _redis():
    """Клиент Redis или None; после сбоя 30 секунд не пробуем — чтобы не задерживать каждый запрос."""
    global _client, _down_until
    if not settings.REDIS_URL or time.monotonic() < _down_until:
        return None
    if _client is None:
        import redis

        _client = redis.Redis.from_url(settings.REDIS_URL, socket_timeout=0.3, socket_connect_timeout=0.3)
    return _client


def hit(key: str, limit: int) -> bool:
    """Засчитать запрос. True — лимит превышен. Ошибка Redis — запрос пропускаем."""
    global _down_until
    r = _redis()
    if r is None:
        return False
    try:
        name = f"rl:{key}:{int(time.time()) // WINDOW}"
        pipe = r.pipeline()
        pipe.incr(name)
        pipe.expire(name, WINDOW * 2)
        return pipe.execute()[0] > limit
    except Exception as e:  # noqa: BLE001 — любой сбой Redis не должен ломать запрос
        _down_until = time.monotonic() + 30
        log.warning("лимит запросов выключен на 30 с: Redis недоступен (%s)", type(e).__name__)
        return False


def _address(request) -> str:
    # за туннелем Cloudflare настоящий адрес — в Cf-Connecting-Ip; за Caddy — первый в X-Forwarded-For
    return (request.headers.get("Cf-Connecting-Ip")
            or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or request.META.get("REMOTE_ADDR", "") or "?")


def _short(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:20]   # сам токен в Redis не кладём


class RateLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        limits = settings.RATE_LIMIT
        if not limits or not request.path.startswith("/api/") or request.method == "OPTIONS":
            return self.get_response(request)
        address = _address(request)
        given = request.headers.get("X-Stage-Key", "")
        if given:
            key = settings.STAGE_KEY
            if key and secrets.compare_digest(given.encode(), key.encode()):
                return self.get_response(request)          # ведущий: пульт и экраны сцены не ограничиваем
            if hit(f"badkey:{address}", limits["bad_key"]):
                return self._refuse()
        auth = request.headers.get("Authorization", "")
        if auth:
            who = _short(auth)
            over = hit(f"t:{who}", limits["token"]) or (
                request.path.startswith(HEAVY) and request.method == "POST" and hit(f"h:{who}", limits["heavy"]))
        else:
            over = hit(f"a:{address}", limits["address"])
        return self._refuse() if over else self.get_response(request)

    @staticmethod
    def _refuse():
        response = JsonResponse({"error": {"code": "too_many_requests",
                                           "message": "Слишком много запросов — подождите минуту"}}, status=429)
        response["Retry-After"] = str(WINDOW)
        return response
