"""API живого демо: вход добровольца по QR и пульт ведущего (по ключу STAGE_KEY)."""
import secrets

from django.conf import settings
from django.db import transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from bank.views import client_json
from flags import services as flag_service
from intervention.services import InterventionError
from sabyr.api import parse

from . import bank as bank_cabinet
from . import health as health_checks
from . import proof as proofs
from . import services
from .models import Stage

TAG = ["stage"]
_Join = inline_serializer("DemoJoinRequest", {"device_id": serializers.CharField(required=False, allow_blank=True,
                                                                                 max_length=64)})
_Call = inline_serializer("StageCallRequest", {"on_call": serializers.BooleanField()})
_Decision = inline_serializer("StageTrustedRequest", {"decision": serializers.ChoiceField(choices=["approve", "decline"])})
_Pin = inline_serializer("StagePinRequest", {"session_id": serializers.IntegerField()})
_Settings = inline_serializer("StageSettingsRequest", {
    "lang": serializers.ChoiceField(choices=["kz", "ru"], required=False),
    # Адрес стенда для телефонов: пустая строка — вернуться к STAGE_PUBLIC_URL из окружения
    "public_url": serializers.URLField(required=False, allow_blank=True, max_length=200),
    # что на проекторе: сцена или кабинет банка; звуки экрана сцены
    "view": serializers.ChoiceField(choices=["scene", "bank"], required=False),
    "sound": serializers.BooleanField(required=False)})


_Flag = inline_serializer("StageFlagRequest", {
    # один флаг: key + enabled; все сразу: all + enabled
    "key": serializers.CharField(required=False, max_length=40),
    "all": serializers.BooleanField(required=False),
    "enabled": serializers.BooleanField()})


def _operator_stage(request, code: str | None = None) -> Stage | None:
    """Пульт и экран сцены — только с ключом ведущего. Без STAGE_KEY в .env сцена выключена."""
    key = settings.STAGE_KEY
    given = request.headers.get("X-Stage-Key", "")
    if not key or not secrets.compare_digest(given.encode(), key.encode()):
        raise InterventionError("stage_forbidden", "Нужен ключ ведущего (STAGE_KEY)", status=403)
    if code is None:
        return None
    stage = Stage.objects.filter(code=code).first()
    if stage is None:
        raise InterventionError("stage_not_found", "Сцена не найдена", status=404)
    return stage


def _session_json(session) -> dict:
    return {"session_id": session.id, "on_call": session.on_call, "recipient": session.scam_account.number}


@extend_schema(summary="Вход добровольца по QR: свежая демо-сессия", tags=TAG, auth=[], request=_Join,
               description="Создаёт изолированные копии героев сценария (Гульнара, её доверенное лицо, счёт мошенника) "
                           "и возвращает токен Гульнары. Повторный вход с того же device_id продолжает ту же сессию.",
               responses={200: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def join(request, code):
    data = parse(_Join, request.data)
    session = services.join(code, data.get("device_id", ""))
    return Response({"token": session.client.api_token, "client": client_json(session.client),
                     **_session_json(session)})


@extend_schema(summary="Демо-сессия текущего клиента (для опроса телефоном)", tags=TAG,
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET"])
def my_session(request):
    session = services.session_for_client(request.user)
    if session is None:
        raise InterventionError("session_ended", "Демо-сессия завершена", status=404)
    role = "client" if session.client_id == request.user.id else "trusted"
    return Response({**_session_json(session), "role": role})


@extend_schema(summary="Сигнал от самого телефона: идёт ли настоящий звонок", tags=TAG, request=_Call,
               description="Приложение для Android с нативным модулем сообщает о звонке, как только он начался или "
                           "закончился. Пульт и экран сцены показывают это сразу, без кнопки ведущего.",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["POST"])
def device_signals(request):
    session = services.report_device_signals(request.user, parse(_Call, request.data)["on_call"])
    return Response({**_session_json(session), "device_call": session.device_call})


@extend_schema(summary="Текущая сцена (создаётся при первом обращении)", tags=TAG, auth=[],
               responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def current(request):
    _operator_stage(request)
    stage = Stage.objects.order_by("-id").first() or Stage.objects.create()
    return Response(services.stage_state(stage))


@extend_schema(summary="Состояние сцены: сессии и события выбранной", tags=TAG, auth=[],
               responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def state(request, code):
    return Response(services.stage_state(_operator_stage(request, code)))


@extend_schema(summary="Кабинет банка: лента остановленных переводов, помеченные счета, счётчики", tags=TAG, auth=[],
               description="Только реальные события текущих демо-сессий. После «Сбросить демо» лента и счётчики пусты.",
               responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def bank(request, code):
    from features import bank_extra   # features читает модели сцены — импорт здесь, без цикла

    stage = _operator_stage(request, code)
    feed = bank_cabinet.bank_feed(stage, stage.lang)
    return Response({**feed, **bank_extra.extras(stage, stage.lang, feed["accounts"])})


@extend_schema(summary="Досье спора по переводу демо-сессии (флаг dispute_dossier)", tags=TAG, auth=[],
               description="Что показали клиенту, что он ответил, решение доверенного лица, записи Fabric и проверка "
                           "совпадения хэшей. Только для ведущего и только по переводам этой сцены.",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def dossier(request, code, transfer_id):
    from features import dossier as dossiers
    from features.views import require

    stage = _operator_stage(request, code)
    require("dispute_dossier")
    data = dossiers.build(stage, transfer_id, stage.lang)
    if data is None:
        raise InterventionError("dossier_not_found", "Перевод не найден на этой сцене", status=404)
    return Response(data)


@extend_schema(summary="Настройки сцены: язык новых демо-сессий и адрес стенда для телефонов", tags=TAG, auth=[],
               description="`public_url` — адрес, который кодирует QR (его записывает `make stage-up` после запуска "
                           "туннеля). Экран сцены и пульт получают новый адрес сразу, без перезапуска.",
               request=_Settings, responses={200: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def stage_settings(request, code):
    stage = _operator_stage(request, code)
    data = parse(_Settings, request.data)
    if "lang" in data:
        stage.lang = data["lang"]
    if "public_url" in data:
        stage.public_url = data["public_url"].rstrip("/")
    for field in ("view", "sound"):
        if field in data:
            setattr(stage, field, data[field])
    stage.save(update_fields=["lang", "public_url", "view", "sound"])
    services.broadcast_stage(stage.id)
    return Response(services.stage_state(stage))


@extend_schema(summary="Сигнал «идёт звонок» для выбранной сессии", tags=TAG, auth=[], request=_Call,
               responses={200: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def call(request, code):
    stage = _operator_stage(request, code)
    services.set_on_call(stage, parse(_Call, request.data)["on_call"])
    return Response(services.stage_state(stage))


@extend_schema(summary="Сценарий сессии «на экране»: «Фейковый магазин» (флаг fake_shop)", tags=TAG, auth=[],
               description="`kind`: `fake_shop` — звонка нет, телефон получает сумму предоплаты; пустая строка — "
                           "вернуть основной сценарий.",
               request=inline_serializer("StageScenarioRequest", {"kind": serializers.CharField(allow_blank=True)}),
               responses={200: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def scenario(request, code):
    from features import scenario as sc   # features читает модели сцены — импорт здесь, без цикла
    from features.views import require

    stage = _operator_stage(request, code)
    require("fake_shop")
    data = parse(inline_serializer("StageScenarioIn", {"kind": serializers.ChoiceField(
        choices=["", sc.FAKE_SHOP], allow_blank=True)}), request.data)
    with transaction.atomic():
        sc.set_scenario(stage, data["kind"])
    return Response(services.stage_state(stage))


@extend_schema(summary="Теневой режим для сессии «на экране» (флаг shadow_mode)", tags=TAG, auth=[],
               description="Включён — переводы добровольца оцениваются как обычно, но проходят без предупреждения; "
                           "решение Sabyr видно только в кабинете банка.",
               request=inline_serializer("StageShadowRequest", {"on": serializers.BooleanField()}),
               responses={200: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def shadow(request, code):
    from features import shadow as sh   # features читает модели сцены — импорт здесь, без цикла
    from features.views import require

    stage = _operator_stage(request, code)
    require("shadow_mode")
    data = parse(inline_serializer("StageShadowIn", {"on": serializers.BooleanField()}), request.data)
    with transaction.atomic():
        sh.set_mode(stage, data["on"])
    return Response(services.stage_state(stage))


@extend_schema(summary="Метка аналитика у перевода: подтверждено или ложное срабатывание (флаг analyst_labels)",
               tags=TAG, auth=[],
               request=inline_serializer("StageLabelRequest", {
                   "transfer_id": serializers.UUIDField(),
                   "label": serializers.ChoiceField(choices=["confirmed", "false_positive"], allow_null=True)}),
               description="Метка сохраняется для дообучения модели и счётчика ложных срабатываний; `label: null` снимает её. "
                           "Только переводы демо-сессий этой сцены, на которых Sabyr вмешался.",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def analyst_label(request, code):
    from features import analyst
    from features.views import require

    stage = _operator_stage(request, code)
    require("analyst_labels")
    data = parse(inline_serializer("StageLabelIn", {
        "transfer_id": serializers.UUIDField(),
        "label": serializers.ChoiceField(choices=["confirmed", "false_positive"], allow_null=True)}), request.data)
    result = analyst.set_label(stage, data["transfer_id"], data["label"])
    services.broadcast_stage(stage.id)   # открытые кабинеты перечитают данные
    return Response(result)


@extend_schema(summary="Теневой прогон: перевод героини на счёт мошенника в теневом режиме (флаг shadow_mode)",
               tags=TAG, auth=[], request=None, responses={200: OpenApiTypes.OBJECT},
               description="Стенд сам проводит проверку перевода сессии «на экране» в теневом режиме: оценка та же, "
                           "клиенту ничего не показано, решение — в журнале теневого режима кабинета банка.")
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def shadow_run(request, code):
    from features import shadow as sh
    from features.views import require

    stage = _operator_stage(request, code)
    require("shadow_mode")
    sh.run(stage)
    return Response(services.stage_state(stage))


@extend_schema(summary="Ответ колл-центра банка для баннера в приложении (флаг call_banner)", tags=TAG, auth=[],
               description="На стенде ведущий отвечает за колл-центр: «банк сейчас звонит клиенту» или нет.",
               request=inline_serializer("StageCallCenterRequest", {"bank_calling": serializers.BooleanField()}),
               responses={200: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def callcenter(request, code):
    from features import callcenter as cc   # features читает модели сцены — импорт здесь, без цикла

    from features.views import require

    stage = _operator_stage(request, code)
    require("call_banner")
    data = parse(inline_serializer("StageCallCenterIn", {"bank_calling": serializers.BooleanField()}), request.data)
    cc.set_stage_status(stage, data["bank_calling"])
    services.notify_stage_sessions(stage)
    services.broadcast_stage(stage.id)
    return Response(services.stage_state(stage))


@extend_schema(summary="Ответ за доверенное лицо выбранной сессии", tags=TAG, auth=[], request=_Decision,
               responses={200: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def trusted(request, code):
    stage = _operator_stage(request, code)
    services.respond_as_trusted(stage, parse(_Decision, request.data)["decision"])
    return Response(services.stage_state(stage))


@extend_schema(summary="Вход доверенным лицом выбранной сессии (телефон ведущего)", tags=TAG, auth=[],
               responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def trusted_login(request, code):
    session = services.pinned_session(_operator_stage(request, code))
    return Response({"token": session.trusted.api_token, "client": client_json(session.trusted),
                     "session_id": session.id})


@extend_schema(summary="Вход владельцем счёта-получателя выбранной сессии (флаг recipient_guard)", tags=TAG, auth=[],
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def recipient_login(request, code):
    from features import recipient_guard
    from features.views import require

    stage = _operator_stage(request, code)
    require("recipient_guard")
    session, owner = recipient_guard.demo_owner(stage)
    return Response({"token": owner.api_token, "client": client_json(owner), "session_id": session.id})


@extend_schema(summary="Выбрать сессию, за которой следят пульт и экран", tags=TAG, auth=[], request=_Pin,
               responses={200: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def pin(request, code):
    stage = _operator_stage(request, code)
    services.pin(stage, parse(_Pin, request.data)["session_id"])
    return Response(services.stage_state(stage))


@extend_schema(summary="Сбросить демо: удалить все сессии сцены", tags=TAG, auth=[], request=None,
               responses={200: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset(request, code):
    stage = _operator_stage(request, code)
    removed = services.reset(stage)
    return Response({"removed": removed, **services.stage_state(stage)})


@extend_schema(summary="Второй акт: клиент другого банка переводит на тот же счёт мошенника", tags=TAG, auth=[],
               request=None, responses={200: OpenApiTypes.OBJECT, 409: OpenApiTypes.OBJECT},
               description="Клиент Банка Б проверяет перевод на счёт мошенника выбранной сессии. Его банк этот счёт "
                           "не видел — отметка приходит из межбанковского реестра. 409 `not_flagged` — первый акт ещё "
                           "не закончился отметкой счёта, `flag_pending` — отметка ещё не попала в блок.")
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def second_act(request, code):
    stage = _operator_stage(request, code)
    services.second_act(stage)
    return Response(services.stage_state(stage))


@extend_schema(summary="Флаги функций: список и переключение (пульт)", tags=TAG, auth=[], request=_Flag,
               description="Всё, что добавлено после золотого тега golden-1, включается флагом. По умолчанию все "
                           "флаги выключены, и стенд ведёт себя как golden-1.",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def flags(request):
    _operator_stage(request)
    if request.method == "POST":
        data = parse(_Flag, request.data)
        if data.get("all"):
            flag_service.set_all(data["enabled"])
        elif data.get("key"):
            flag_service.set_flag(data["key"], data["enabled"])
        else:
            raise InterventionError("flag_unknown", "Укажите key или all", status=400)
        if not flag_service.enabled("call_banner"):
            from features import callcenter as cc

            cc.clear()   # флаг выключили — ответ колл-центра возвращается к «банк не звонит»
        if not flag_service.enabled("shadow_mode"):
            from features import shadow as sh

            sh.clear()
        if not flag_service.enabled("fake_shop"):
            from features import scenario as sc

            sc.clear()
        services.broadcast_flags()
    return Response({"flags": flag_service.describe()})


@extend_schema(summary="Готовность стенда к показу", tags=TAG, auth=[], responses={200: OpenApiTypes.OBJECT},
               description="Backend, демо-данные, Redis, реестр Fabric, настройки и остаток лимита LLM. "
                           "Запросов к LLM не делает.")
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health(request):
    _operator_stage(request)
    return Response(health_checks.report())


@extend_schema(summary="Отметка служебного процесса стенда (сторож туннеля)", tags=TAG, auth=[],
               request=inline_serializer("StageHeartbeat", {"name": serializers.CharField(max_length=32),
                                                            "detail": serializers.DictField(required=False)}),
               responses={200: OpenApiTypes.OBJECT})
@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def heartbeat(request):
    from features import health_extra

    _operator_stage(request)
    if request.method == "GET":   # отметки по началу имени: так скрипт журнала забирает времена репетиций
        return Response({"rows": health_extra.beats(request.query_params.get("prefix", "")[:32])})
    data = parse(inline_serializer("StageHeartbeatIn", {"name": serializers.CharField(max_length=32),
                                                        "detail": serializers.DictField(required=False)}), request.data)
    return Response(health_extra.beat(data["name"], data.get("detail") or {}))


@extend_schema(summary="Проба LLM одним настоящим запросом (расходует лимит ключа)", tags=TAG, auth=[], request=None,
               responses={200: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def health_llm(request):
    _operator_stage(request)
    return Response(health_checks.probe_llm())


@extend_schema(summary="Квитанция: запись реестра сверена с тем, что показали клиенту (только демо-сессии)",
               description="Сервер заново считает хэши предупреждения и ответов клиента и сверяет их с записью, "
                           "прочитанной из Fabric. В ответе и «подделка»: хэш той же записи с изменённым риском.",
               tags=TAG, auth=[], responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def proof(request, transfer_hash):
    data = proofs.build(transfer_hash) if len(transfer_hash) == 64 else None
    if data is None:
        raise InterventionError("proof_not_found", "Квитанция не найдена", status=404)
    return Response(data)
