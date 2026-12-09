"""Список флагов. Ключ → (название для пульта, что включает, виден ли флаг приложению клиента).

Флаг добавляется сюда вместе с функцией. Неизвестный ключ включить нельзя — опечатка на пульте не создаст
«мёртвый» флаг. `client=True` — значение отдаётся приложению без авторизации (GET /api/flags): по нему
приложение показывает или прячет свою часть функции; в таких флагах не должно быть ничего секретного.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Flag:
    key: str
    title: str
    about: str
    client: bool = False
    group: str = "Функции"


FLAGS: tuple[Flag, ...] = ()

BY_KEY: dict[str, Flag] = {}


def register(*flags: Flag) -> None:
    global FLAGS
    for f in flags:
        if f.key in BY_KEY:
            raise ValueError(f"флаг {f.key} уже есть")
        BY_KEY[f.key] = f
    FLAGS = FLAGS + flags


register(
    Flag("recent_call", "«Трубку положили»",
         "Правило (не модель): перевод новому получателю в течение 30 минут после звонка — причина «недавний "
         "звонок» первой, риск не ниже предупреждения. Звонок с пульта: включить и выключить.",
         client=True, group="Сценарий"),
    Flag("call_banner", "Баннер «Банк вам сейчас не звонит»",
         "Клиент открыл приложение во время звонка — на главном экране ответ колл-центра банка. На стенде ответ "
         "задаёт пульт: это точка интеграции с банком.",
         client=True, group="Сценарий"),
)
