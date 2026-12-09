"""API новых функций. Каждая ручка отвечает 404 `feature_off`, пока её флаг выключен."""
import re
from decimal import Decimal, InvalidOperation

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from django.http import HttpResponse
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from flags import services as flags
from intervention.services import InterventionError

from sabyr.api import lang_of

from . import callcenter, next_steps, recipient_guard, report_scam, safe, scenario, voice

TAG = ["features"]

_RANGE = re.compile(r"bytes=(\d{0,12})-(\d{0,12})$")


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


@extend_schema(summary="«Что вам скажут дальше»: шаги схемы и следующая фраза мошенника (флаг next_steps)", tags=TAG,
               description="Шаблонная подсказка по своему переводу, на котором Sabyr показал предупреждение или паузу: "
                           "шкала из четырёх шагов схемы, текущий шаг и фраза, которую мошенник скажет следующей. "
                           "`source` всегда `template` — языковая модель не участвует.",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET"])
def next_steps_view(request, transfer_id):
    require("next_steps")
    data = next_steps.for_transfer(request.user, transfer_id, lang_of(request))
    if data is None:
        raise InterventionError("transfer_not_found", "Перевод не найден", status=404)
    return Response(data)


@extend_schema(summary="Sabyr для получателя: похож ли мой счёт на транзитный (флаг recipient_guard)", tags=TAG,
               description="Предупреждение владельцу счёта по тем же правилам, что и причины риска: всплеск входящих "
                           "на новый счёт, незнакомые отправители, быстрый вывод. `show` — показывать ли карточку; "
                           "`source` всегда `rules` — языковая модель не участвует.",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET"])
def recipient_guard_view(request):
    require("recipient_guard")
    return Response(recipient_guard.status(request.user, lang_of(request)))


@extend_schema(summary="«Это не мои операции» — сообщить в банк (флаг recipient_guard)", tags=TAG, request=None,
               description="Сохраняет сообщение владельца счёта для банка. Наружу ничего не отправляется; "
                           "повторный вызов новой записи не создаёт.",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["POST"])
def recipient_guard_report(request):
    require("recipient_guard")
    recipient_guard.report(request.user)
    return Response(recipient_guard.status(request.user, lang_of(request)))


@extend_schema(summary="«Меня обманули»: сообщить о состоявшемся переводе (флаг report_scam)", tags=TAG, request=None,
               description="Только свой исполненный перевод не старше 30 дней. Счёт получателя помечается в журнале, "
                           "в ответе — ссылка на черновик заявления в полицию (PDF, живёт 15 минут). Наружу ничего "
                           "не отправляется. Повторный вызов возвращает ту же запись.",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["POST"])
def scam_report(request, transfer_id):
    require("report_scam")
    return Response(report_scam.report(request.user, transfer_id))


@extend_schema(summary="Мои сообщения «Меня обманули» (флаг report_scam)", tags=TAG,
               description="`items` — отправленные сообщения со ссылкой на черновик; `available` — переводы, о которых "
                           "ещё можно сообщить. В демо-сессии заготовленная история в `available` не попадает.",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET"])
def scam_reports(request):
    require("report_scam")
    return Response(report_scam.mine(request.user))


@extend_schema(summary="Черновик заявления в полицию, PDF (флаг report_scam)", tags=TAG, auth=[],
               description="Открывается по подписанной ссылке из ответа «Меня обманули»; ссылка живёт 15 минут "
                           "и ведёт только к одному документу. `?lang=kz` — на казахском.",
               responses={(200, "application/pdf"): OpenApiTypes.BINARY, 404: OpenApiTypes.OBJECT})
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def scam_statement(request, token):
    require("report_scam")
    transfer = report_scam.transfer_from_link(token)
    lang = "kz" if request.query_params.get("lang") in ("kz", "kk") else "ru"
    response = HttpResponse(report_scam.statement_pdf(transfer, lang), content_type="application/pdf")
    response["Content-Disposition"] = 'inline; filename="sabyr-statement-draft.pdf"'
    response["Cache-Control"] = "no-store"
    return response


@extend_schema(summary="Ссылки на озвучку реплик помощника (флаг assistant_voice)", tags=TAG,
               description="`available: false` — сервис синтеза речи не поднят, кнопки «Прослушать» нет. "
                           "`items[].n` — номер реплики помощника по порядку, `url` — подписанная ссылка на звук (30 минут).",
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET"])
def voice_links(request, transfer_id):
    require("assistant_voice")
    return Response(voice.links(request.user, transfer_id))


@extend_schema(summary="Озвученная реплика помощника (флаг assistant_voice)", tags=TAG, auth=[],
               description="Звук по подписанной ссылке: синтезируется сервисом стенда при первом обращении, "
                           "затем отдаётся из базы. Текст во внешние сервисы не уходит.",
               responses={(200, "audio/mpeg"): OpenApiTypes.BINARY, 404: OpenApiTypes.OBJECT, 503: OpenApiTypes.OBJECT})
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def voice_clip(request, token):
    require("assistant_voice")
    saved = voice.clip(token)
    audio = bytes(saved.audio)
    # Safari (iPhone) просит звук кусками (Range) и без ответа 206 не играет
    start, end, partial = 0, len(audio) - 1, False
    m = _RANGE.fullmatch(request.headers.get("Range", "").strip())
    if m and audio:
        if m.group(1) == "" and m.group(2):                    # bytes=-N — последние N байт
            start = max(0, len(audio) - int(m.group(2)))
        elif m.group(1):
            start = int(m.group(1))
            end = min(int(m.group(2)), end) if m.group(2) else end
        if start > end:
            response = HttpResponse(status=416)
            response["Content-Range"] = f"bytes */{len(audio)}"
            return response
        partial = True
    response = HttpResponse(audio[start:end + 1], content_type=saved.mime, status=206 if partial else 200)
    if partial:
        response["Content-Range"] = f"bytes {start}-{end}/{len(audio)}"
    response["Cache-Control"] = "private, max-age=1800"
    response["Accept-Ranges"] = "bytes"
    return response


@extend_schema(methods=["GET"], summary="Мой «Сейф» (флаг safe)", tags=TAG,
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@extend_schema(methods=["PUT"], summary="Задать сумму «Сейфа» (флаг safe)", tags=TAG, request=OpenApiTypes.OBJECT,
               description="`{amount}` — сумма, которую нельзя перевести без паузы 24 часа и доверенного лица. "
                           "Увеличение действует сразу, уменьшение и обнуление — через 24 часа (`pending`).",
               responses={200: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@extend_schema(methods=["DELETE"], summary="Отменить отложенное уменьшение «Сейфа» (флаг safe)", tags=TAG,
               responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT})
@api_view(["GET", "PUT", "DELETE"])
def safe_view(request):
    require("safe")
    if request.method == "PUT":
        try:
            amount = Decimal(str(request.data.get("amount")))
        except (InvalidOperation, TypeError, ValueError):
            raise InterventionError("bad_amount", "Сумма сейфа — целое число тенге, не меньше нуля", status=400)
        if not amount.is_finite():
            raise InterventionError("bad_amount", "Сумма сейфа — целое число тенге, не меньше нуля", status=400)
        return Response(safe.set_amount(request.user, amount))
    if request.method == "DELETE":
        return Response(safe.cancel_change(request.user))
    return Response(safe.view(request.user))
