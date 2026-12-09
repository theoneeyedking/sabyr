"""B7. Адаптер Антифрод-центра Национального банка РК (флаг antifraud_adapter).

Банк по закону сверяет перевод с базами центра — «о попытках» и «о событиях» (docs/competitors.md, раздел
«Проверка фактов для слайдов»). У стенда доступа к центру нет и быть не может: его даёт только банк-участник.
Поэтому здесь — интерфейс, который реализует банк, и ТЕСТОВАЯ ЗАГЛУШКА, которая ничего не выдумывает: на любой
запрос отвечает «не подключено — нужен доступ банка». Отметок центра на стенде нет, и заглушка их не рисует.

Подключение настоящего центра: класс с тем же интерфейсом и путь к нему в `SABYR["ANTIFRAUD_ADAPTER"]`.
Основной путь (оценка риска, пауза, реестр) адаптер не трогает: он только показывает место под отметку центра
в карточке счёта получателя в кабинете банка.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Protocol

import logging

from django.conf import settings
from django.utils.module_loading import import_string

log = logging.getLogger(__name__)

# статусы отметки центра для счёта получателя
NOT_CONNECTED = "not_connected"   # источник не подключён — ответа нет
CLEAR = "clear"                   # центр ответил: счёта в базах нет
ATTEMPTS = "attempts_base"        # счёт в базе о попытках (по заявлениям клиентов)
EVENTS = "events_base"            # счёт в базе о событиях (подтверждённые хищения)

NEEDS_ACCESS = {"ru": "нужен доступ банка", "kz": "банк берген рұқсат қажет"}


@dataclass(frozen=True)
class CenterMark:
    """Ответ центра о счёте получателя."""
    status: str
    source: str          # кто ответил: "test_stub" — заглушка стенда, у настоящего адаптера — своё имя
    connected: bool
    note: str

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ReportReceipt:
    """Что стало с сообщением в центр о попытке мошенничества."""
    sent: bool
    source: str
    note: str

    def as_dict(self) -> dict:
        return asdict(self)


class AntifraudCenter(Protocol):
    """Интерфейс, который реализует банк. Номера счетов и ИИН за пределы банка уходят только отсюда."""
    name: str
    connected: bool      # есть ли у банка рабочий канал к центру

    def check_recipient(self, account_number: str, lang: str = "ru") -> CenterMark:
        """Сверка получателя с базами центра перед переводом."""

    def report_attempt(self, transfer_id: str, account_number: str, lang: str = "ru") -> ReportReceipt:
        """Сообщить в центр о попытке (перевод остановлен клиентом или доверенным лицом)."""


class TestStub:
    """Тестовая заглушка: центр не подключён. Никогда не возвращает отметку — ни «чисто», ни «в базе»."""
    name = "test_stub"
    connected = False

    def check_recipient(self, account_number: str, lang: str = "ru") -> CenterMark:
        return CenterMark(status=NOT_CONNECTED, source=self.name, connected=False,
                          note=NEEDS_ACCESS.get(lang, NEEDS_ACCESS["ru"]))

    def report_attempt(self, transfer_id: str, account_number: str, lang: str = "ru") -> ReportReceipt:
        return ReportReceipt(sent=False, source=self.name, note=NEEDS_ACCESS.get(lang, NEEDS_ACCESS["ru"]))


def adapter() -> AntifraudCenter:
    path = settings.SABYR.get("ANTIFRAUD_ADAPTER") or "features.antifraud.TestStub"
    try:
        return import_string(path)()
    except ImportError:
        # опечатка в настройке не должна ронять кабинет банка: остаётся честное «не подключён»
        log.error("ANTIFRAUD_ADAPTER=%s не загружается — работает тестовая заглушка", path)
        return TestStub()


def summary(lang: str = "ru") -> dict:
    """Строка для кабинета банка: какой адаптер стоит и подключён ли центр."""
    a = adapter()
    return {"adapter": a.name, "connected": bool(a.connected),
            "note": "" if a.connected else NEEDS_ACCESS.get(lang, NEEDS_ACCESS["ru"])}


def recipient_mark(account_number: str, lang: str = "ru") -> dict:
    return adapter().check_recipient(account_number, lang).as_dict()
