"""Флаги для приложения клиента: только те, что помечены client=True, без авторизации."""
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from . import services


@extend_schema(summary="Флаги функций, видимые приложению", tags=["flags"], auth=[],
               description="Новые функции включаются переключателями на пульте (страница /stage/flags.html). "
                           "Приложение показывает свою часть функции, только если её флаг включён.",
               responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def client_flags(request):
    return Response({"flags": services.client_values()})
