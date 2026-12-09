"""API новых функций. Каждая ручка отвечает 404 `feature_off`, пока её флаг выключен."""
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view
from rest_framework.response import Response

from flags import services as flags
from intervention.services import InterventionError

from . import callcenter, scenario

TAG = ["features"]


def require(flag: str) -> None:
    if not flags.enabled(flag):
        raise InterventionError("feature_off", "Функция выключена", status=404)


@extend_schema(summary="Звонит ли клиенту банк прямо сейчас (флаг call_banner)", tags=TAG,
               description="Точка интеграции с колл-центром банка. `source`: `stage_control` — значение задано с пульта "
                           "живого демо, `not_connected` — источник не подключён (баннер не показывается).",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET"])
def callcenter_status(request):
    require("call_banner")
    return Response(callcenter.client_status(request.user))


@extend_schema(summary="Сценарий демо-сессии, выбранный с пульта (флаг fake_shop)", tags=TAG,
               description="`kind`: `fake_shop` или null. Для `fake_shop` — сумма предоплаты и счёт получателя "
                           "для формы перевода. Оценка риска от сценария не зависит.",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET"])
def scenario_status(request):
    require("fake_shop")
    return Response(scenario.client_view(request.user))
