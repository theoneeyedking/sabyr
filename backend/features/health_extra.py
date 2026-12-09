"""Дополнительные строки страницы готовности (`/stage/health.html`, `make preflight`).

- сторож туннеля: скрипт `scripts/tunnel_watch.py` раз в несколько секунд отмечается на стенде; строка есть,
  только когда у сцены задан публичный адрес (QR ведёт в интернет);
- сервис речи: строка есть, только когда включён флаг `assistant_voice`.

Любая ошибка здесь не должна ломать основную проверку готовности — её вызывающий код ловит исключения.
"""
from __future__ import annotations

from django.utils import timezone

from flags import services as flags

from .models import Heartbeat

OK, WARN = "ok", "warn"
STALE_SECONDS = 60
STALE_SESSION_HOURS = 12


def beat(name: str, detail: dict) -> dict:
    row, _ = Heartbeat.objects.update_or_create(name=name[:32], defaults={"detail": detail})
    return {"name": row.name, "at": row.at.isoformat()}


def beats(prefix: str) -> list[dict]:
    rows = list(Heartbeat.objects.filter(name__startswith=prefix).order_by("-at")[:200])[::-1]   # последние 200, по времени
    return [{"name": r.name, "at": r.at.isoformat(), "detail": r.detail} for r in rows]


def _tunnel(public_url: str) -> dict | None:
    if not public_url.startswith("https://"):
        return None   # адреса нет или это план Б (локальная сеть, http://<адрес ноутбука>) — туннеля нет, сторожить нечего
    title = "Сторож туннеля"
    row = Heartbeat.objects.filter(name="tunnel").first()
    if row is None:
        return {"id": "tunnel_watch", "title": title, "status": WARN,
                "detail": "Не запущен: если туннель упадёт, адрес в QR устареет. Запустить — make tunnel-watch"}
    age = int((timezone.now() - row.at).total_seconds())
    d = row.detail or {}
    restarts = f"перезапусков: {d.get('restarts', 0)}"
    if age > STALE_SECONDS:
        return {"id": "tunnel_watch", "title": title, "status": WARN,
                "detail": f"Не отмечался {age} с — похоже, остановлен. Запустить — make tunnel-watch"}
    if not d.get("ok", False):
        return {"id": "tunnel_watch", "title": title, "status": WARN,
                "detail": f"Публичный адрес сейчас не отвечает, сторож перезапускает туннель ({restarts})"}
    return {"id": "tunnel_watch", "title": title, "status": OK,
            "detail": f"Следит за публичным адресом, проверка {age} с назад; {restarts}"}


def _voice() -> dict | None:
    if not flags.enabled("assistant_voice"):
        return None
    from . import voice

    if voice.available():
        return {"id": "voice", "title": "Сервис речи («Прослушать»)", "status": OK, "detail": "Отвечает"}
    return {"id": "voice", "title": "Сервис речи («Прослушать»)", "status": WARN,
            "detail": "Не отвечает: кнопки «Прослушать» в приложении не будет. Поднять — make voice-up"}


_WEAK = {"", "dev-only-insecure-key", "change-me-please", "change-me", "secret", "test"}


def _secrets() -> dict:
    """Секреты стенда: значения не печатаются, только «задан надёжный / нет»."""
    from django.conf import settings

    title = "Секреты и защита открытого стенда"
    bad = []
    if settings.SECRET_KEY in _WEAK or len(settings.SECRET_KEY) < 32:
        bad.append("DJANGO_SECRET_KEY — значение по умолчанию или короче 32 знаков (им подписаны ссылки на PDF и озвучку)")
    if settings.STAGE_KEY in _WEAK or len(settings.STAGE_KEY) < 16:
        bad.append("STAGE_KEY короче 16 знаков")
    if not settings.LEDGER_GATEWAY_TOKEN:
        bad.append("LEDGER_GATEWAY_TOKEN не задан")
    if settings.DEBUG:
        bad.append("DJANGO_DEBUG включён")
    if bad:
        return {"id": "secrets", "title": title, "status": WARN, "detail": "; ".join(bad) + ". Исправить в .env → up -d backend ws"}
    limit = "лимит запросов включён" if settings.RATE_LIMIT and settings.REDIS_URL else "лимит запросов ВЫКЛЮЧЕН"
    return {"id": "secrets", "title": title, "status": OK if "включён" in limit else WARN,
            "detail": f"Ключи заданы, отладка выключена, {limit}"}


def _stale_sessions() -> dict | None:
    """Сессии со вчерашних репетиций: занимают места зала и попадают в счётчики кабинета банка."""
    from datetime import timedelta

    from stage.models import DemoSession

    n = DemoSession.objects.filter(created_at__lt=timezone.now() - timedelta(hours=STALE_SESSION_HOURS)).count()
    if not n:
        return None
    return {"id": "stale_sessions", "title": "Старые демо-сессии", "status": WARN,
            "detail": f"Сессий старше {STALE_SESSION_HOURS} ч: {n}. Убрать — «Сброс» на пульте или make stage-clean"}


def checks(public_url: str) -> list[dict]:
    return [c for c in (_tunnel(public_url), _voice(), _secrets(), _stale_sessions()) if c]
