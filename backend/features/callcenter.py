"""B3. Баннер «Банк вам сейчас не звонит» (флаг call_banner).

Клиент открывает приложение во время звонка. Приложение спрашивает банк: «ваш колл-центр сейчас говорит с этим
клиентом?» — и показывает ответ. Сам вопрос к колл-центру — точка интеграции с банком: у Sabyr её нет и быть
не может без банка. На стенде ответ задаёт ведущий с пульта (source = "stage_control"); у клиента вне живого
демо источник не подключён (source = "not_connected"), и баннер не показывается.
"""
from __future__ import annotations

from bank.models import Client
from stage.models import DemoSession, Stage

from .models import CallCenterStatus


def stage_status(stage: Stage) -> dict:
    row = CallCenterStatus.objects.filter(stage=stage).first()
    return {"bank_calling": bool(row and row.bank_calling), "source": "stage_control"}


def client_status(client: Client) -> dict:
    session = DemoSession.objects.filter(client=client).select_related("stage").first()
    if session is None:
        return {"bank_calling": False, "source": "not_connected"}
    return stage_status(session.stage)


def set_stage_status(stage: Stage, bank_calling: bool) -> dict:
    CallCenterStatus.objects.update_or_create(stage=stage, defaults={"bank_calling": bank_calling})
    return stage_status(stage)


def clear(stage: Stage | None = None) -> None:
    """Вернуть ответ «банк не звонит»: при сбросе демо и при выключении флага — чтобы «Звонит банк», забытое
    после репетиции, не досталось следующему добровольцу посреди звонка мошенника."""
    rows = CallCenterStatus.objects.all() if stage is None else CallCenterStatus.objects.filter(stage=stage)
    rows.update(bank_calling=False)
