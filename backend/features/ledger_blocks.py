"""Номер блока Fabric по идентификатору транзакции — для досье спора.

Backend хранит только txId записи (LedgerOutbox.tx_id). Номер блока знает шлюз реестра: его открытый поток
событий /events (тот же, что читает «Обозреватель реестра») при подключении отдаёт историю «блок — транзакция».
Здесь он читается до маркера конца истории. Только чтение; при любой ошибке номера блоков просто не показываются.
"""
from __future__ import annotations

import json
import logging
import urllib.request

from django.conf import settings

log = logging.getLogger(__name__)


def by_tx(timeout: float = 3.0) -> dict[str, int]:
    base = (settings.LEDGER_GATEWAY_URL or "").rstrip("/")
    if not base:
        return {}
    found: dict[str, int] = {}
    try:
        with urllib.request.urlopen(f"{base}/events", timeout=timeout) as stream:
            for raw in stream:
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("event: ready"):
                    break                      # история закончилась, дальше — живые события
                if line.startswith("data: "):
                    try:
                        ev = json.loads(line[6:])
                    except ValueError:
                        continue
                    if isinstance(ev, dict) and ev.get("txId") and isinstance(ev.get("block"), int):
                        found[ev["txId"]] = ev["block"]
    except Exception as e:  # noqa: BLE001 — досье должно открыться и без номеров блоков
        log.warning("номера блоков из шлюза реестра не получены: %s", e)
    return found
