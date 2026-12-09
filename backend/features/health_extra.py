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


def beat(name: str, detail: dict) -> dict:
    row, _ = Heartbeat.objects.update_or_create(name=name[:32], defaults={"detail": detail})
    return {"name": row.name, "at": row.at.isoformat()}


def _tunnel(public_url: str) -> dict | None:
    if not public_url:
        return None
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


def checks(public_url: str) -> list[dict]:
    return [c for c in (_tunnel(public_url), _voice()) if c]
