"""Чтение и переключение флагов. Значение читается из базы при каждом обращении: процессов несколько
(gunicorn, uvicorn), а переключатель на пульте должен действовать сразу и везде."""
from __future__ import annotations

from .models import FeatureFlag
from . import registry
from .registry import BY_KEY


def enabled(key: str) -> bool:
    if key not in BY_KEY:
        raise KeyError(f"неизвестный флаг {key}")
    return FeatureFlag.objects.filter(key=key, enabled=True).exists()


def values() -> dict[str, bool]:
    # список читается в момент вызова: флаги регистрируются при загрузке своих модулей
    if not registry.FLAGS:
        return {}   # флагов нет — в базу не ходим: состояние сцены не должно зависеть от этой таблицы
    on = set(FeatureFlag.objects.filter(enabled=True).values_list("key", flat=True))
    return {f.key: f.key in on for f in registry.FLAGS}


def client_values() -> dict[str, bool]:
    """То, что видно приложению клиента без авторизации."""
    all_values = values()
    return {f.key: all_values[f.key] for f in registry.FLAGS if f.client}


def describe() -> list[dict]:
    all_values = values()
    return [{"key": f.key, "title": f.title, "about": f.about, "group": f.group, "client": f.client,
             "enabled": all_values[f.key]} for f in registry.FLAGS]


def set_flag(key: str, on: bool) -> None:
    if key not in BY_KEY:
        from intervention.services import InterventionError   # intervention сам читает флаги — импорт здесь, без цикла

        raise InterventionError("flag_unknown", f"Нет флага «{key}»", status=404)
    FeatureFlag.objects.update_or_create(key=key, defaults={"enabled": on})


def set_all(on: bool) -> None:
    for f in registry.FLAGS:
        FeatureFlag.objects.update_or_create(key=f.key, defaults={"enabled": on})
