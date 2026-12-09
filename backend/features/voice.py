"""E6. Голос помощника (флаг assistant_voice): кнопка «Прослушать» у реплики помощника, казахский и русский.

Пожилому человеку проще услышать вопрос, чем прочитать. Казахского голоса на телефонах обычно нет, поэтому
речь синтезирует отдельный сервис стенда `tts` (Piper, открытые голоса, работает без интернета) — текст наружу
не уходит. Звук не включается сам: только по нажатию.

Сервис не поднят или не отвечает — `available: false`, кнопки в приложении нет; помощник работает как раньше.
Готовая запись хранится в таблице `SpeechClip`, повторное нажатие сервис не нагружает.
"""
from __future__ import annotations

import logging
import re
import time

import requests
from django.conf import settings
from django.core import signing

from assistant.models import AssistantMessage
from bank.models import Client, Transfer
from intervention.services import InterventionError

from .models import SpeechClip

log = logging.getLogger(__name__)

LINK_SECONDS = 30 * 60
MAX_CHARS = 700
_SALT = "sabyr.assistant-voice"
_KZ = re.compile(r"[әғқңөұүһіӘҒҚҢӨҰҮҺІ]")
_health = {"at": 0.0, "ok": False}


def _url() -> str:
    return (settings.SABYR.get("TTS_URL") or "").rstrip("/")


def available() -> bool:
    """Отвечает ли сервис синтеза. Проверка короткая и кэшируется на 20 секунд."""
    if not _url():
        return False
    now = time.monotonic()
    if now - _health["at"] > 20:
        try:
            ok = requests.get(f"{_url()}/health", timeout=0.7).status_code == 200
        except requests.RequestException:
            ok = False
        _health.update(at=now, ok=ok)
    return _health["ok"]


def lang_of_text(text: str, fallback: str = "ru") -> str:
    """Казахский узнаём по буквам, которых нет в русском: язык реплики важнее языка интерфейса."""
    return "kz" if _KZ.search(text) else "ru" if fallback != "kz" or re.search(r"[а-яА-Я]", text) else "kz"


def links(client: Client, transfer_id) -> dict:
    """Ссылки на озвучку реплик помощника по своему переводу: номер реплики помощника по порядку → адрес."""
    transfer = Transfer.objects.filter(id=transfer_id, sender_account__owner=client).first()
    if transfer is None:
        raise InterventionError("transfer_not_found", "Перевод не найден", status=404)
    if not available() or not _allowed(client):
        return {"available": False, "items": []}
    ids = AssistantMessage.objects.filter(transfer=transfer, role="assistant").values_list("id", flat=True)
    return {"available": True,
            "items": [{"n": n, "url": f"/api/speech/{signing.dumps(mid, salt=_SALT)}"} for n, mid in enumerate(ids)]}


def _allowed(client: Client) -> bool:
    """В живом демо озвучка — только у сессии «на экране»: синтез идёт по одной реплике, зал забил бы очередь."""
    from stage.models import DemoSession

    session = DemoSession.objects.filter(client=client).select_related("stage").first()
    return session is None or session.stage.pinned_id == session.id


def clip(token: str) -> SpeechClip:
    """Запись по подписанной ссылке; при первом обращении — синтез и сохранение."""
    try:
        message_id = signing.loads(token, salt=_SALT, max_age=LINK_SECONDS)
    except signing.BadSignature:
        raise InterventionError("link_expired", "Ссылка устарела", status=404)
    message = (AssistantMessage.objects.select_related("transfer__sender_account__owner")
               .filter(id=message_id, role="assistant").first())
    if message is None:
        raise InterventionError("not_found", "Реплика не найдена", status=404)
    saved = SpeechClip.objects.filter(message=message).first()
    if saved:
        return saved
    lang = lang_of_text(message.text, message.transfer.sender_account.owner.lang)
    same = SpeechClip.objects.filter(message__text=message.text, lang=lang).first()
    if same:   # та же реплика уже озвучена (заготовленные тексты повторяются) — второй раз не синтезируем
        saved, _ = SpeechClip.objects.get_or_create(message=message, defaults={
            "lang": same.lang, "mime": same.mime, "audio": bytes(same.audio)})
        return saved
    try:
        r = requests.post(f"{_url()}/speak", json={"text": message.text[:MAX_CHARS], "lang": lang}, timeout=12)
        r.raise_for_status()
    except requests.RequestException as e:
        log.warning("синтез речи недоступен: %s", type(e).__name__)
        _health.update(at=time.monotonic(), ok=False)
        raise InterventionError("voice_unavailable", "Озвучка сейчас недоступна", status=503)
    saved, _ = SpeechClip.objects.get_or_create(message=message, defaults={
        "lang": lang, "mime": r.headers.get("Content-Type", "audio/mpeg").split(";")[0], "audio": r.content})
    return saved
