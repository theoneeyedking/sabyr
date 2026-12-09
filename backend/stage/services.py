"""Демо-сессии для сцены: копии героев сценария, снимок состояния для пульта, рассылка событий по WebSocket."""
from __future__ import annotations

import logging
import secrets
from contextlib import nullcontext
from datetime import timedelta
from decimal import Decimal

from asgiref.sync import async_to_sync
from django.conf import settings
from django.db import connection, transaction
from django.db.models import F as F_
from django.db.models import Exists, OuterRef, Q, Sum
from django.utils import timezone

from assistant.providers import llm_blocked
from bank.demo import AIDOS_ACCOUNT, DANIYAR_ACCOUNT, DROP_ACCOUNT, DROP_AGE_DAYS, GULNARA_ACCOUNT
from bank.models import Account, Bank, Client, Loan, Transfer
from flags import services as flag_service
from intervention.services import InterventionError, check_transfer, present_transfer, trusted_respond
from ledgerclient import hashing
from ledgerclient import service as ledger_service
from ledgerclient.client import get_ledger
from ledgerclient.models import KnownFlag, LedgerOutbox, WarningEvidence
from risk.models import RecipientPassport
from sabyr_ml import features as F
from trusted.models import TrustedContact, TrustedRequest

from .models import DemoSession, Stage

log = logging.getLogger(__name__)

# Сколько сессий живёт одновременно. Сверх предела самая старая сессия не с экрана завершается:
# по QR с проектора может зайти весь зал, и добровольцу отказывать нельзя. Предел мягкий: одновременные
# входы могут превысить его на несколько сессий.
MAX_SESSIONS_PER_STAGE = 60
# Второй акт: клиент другого банка переводит на тот же счёт мошенника
SECOND_ACT_AMOUNT = Decimal("60000")
SECOND_ACT_SIGNALS = {"on_call": False, "screen_share": False, "session_seconds": 80}


# --------------------------------------------------------------------------- копии героев
def _template() -> tuple[Account, Account, Account]:
    accounts = {a.number: a for a in Account.objects.select_related("owner").filter(
        number__in=[GULNARA_ACCOUNT, DANIYAR_ACCOUNT, DROP_ACCOUNT])}
    if len(accounts) != 3:
        raise InterventionError("demo_not_seeded", "Демо-данные не загружены (manage.py seed_demo)", status=503)
    return accounts[GULNARA_ACCOUNT], accounts[DANIYAR_ACCOUNT], accounts[DROP_ACCOUNT]


def _unique(make, exists) -> str:
    for _ in range(20):
        value = make()
        if not exists(value):
            return value
    raise RuntimeError("не удалось подобрать уникальное значение")


def _new_phone() -> str:
    # +7 799 … — синтетический диапазон, в демо-данных seed_demo не встречается
    return _unique(lambda: "+7799" + "".join(secrets.choice("0123456789") for _ in range(7)),
                   lambda v: Client.objects.filter(phone=v).exists())


def _new_number() -> str:
    return _unique(lambda: "KZ00SBA9" + "".join(secrets.choice("0123456789") for _ in range(12)),
                   lambda v: Account.objects.filter(number=v).exists())


def _seeded_balance(account: Account, seeded_at) -> Decimal:
    """Баланс героя на момент заливки данных. Переводы, сделанные на исходных героях после seed_demo
    (репетиция в обычном приложении, e2e-прогон), не должны менять то, что увидит доброволец."""
    later = Transfer.objects.filter(status=Transfer.Status.CONFIRMED, created_at__gt=seeded_at)
    spent = later.filter(sender_account=account).aggregate(s=Sum("amount"))["s"] or Decimal(0)
    received = later.filter(recipient_account=account).aggregate(s=Sum("amount"))["s"] or Decimal(0)
    return account.balance + spent - received


def _copy_person(account: Account, seeded_at, lang: str | None = None) -> tuple[Client, Account]:
    o = account.owner
    client = Client.objects.create(bank_id=o.bank_id, full_name=o.full_name, age=o.age, phone=_new_phone(),
                                   lang=lang or o.lang, is_demo=False)
    copy = Account.objects.create(number=_new_number(), bank_id=account.bank_id, owner=client,
                                  display_name=account.display_name, opened_at=account.opened_at,
                                  balance=_seeded_balance(account, seeded_at))
    return client, copy


def _seeded_at(drop: Account):
    """Когда заливались демо-данные: счёт мошенника открыт ровно за DROP_AGE_DAYS дней до заливки."""
    return drop.opened_at + timedelta(days=DROP_AGE_DAYS)


@transaction.atomic
def create_session(stage: Stage, device_id: str = "") -> DemoSession:
    """Свежая изолированная копия сценария. История сдвигается во времени так, будто данные залиты только что:
    иначе через сутки после seed_demo «дроп» перестал бы выглядеть новым, а входящие — свежими."""
    g_acc, d_acc, drop = _template()
    seeded_at = _seeded_at(drop)
    shift = timezone.now() - seeded_at

    gulnara, g_copy = _copy_person(g_acc, seeded_at, stage.lang)
    daniyar, d_copy = _copy_person(d_acc, seeded_at)
    scammer, s_copy = _copy_person(drop, seeded_at)
    for acc in (g_copy, d_copy, s_copy):
        acc.opened_at += shift
        acc.save(update_fields=["opened_at"])
    contact = TrustedContact.objects.create(client=gulnara, trusted=daniyar, relation="son")
    # Сын привязан давно (как у исходной Гульнары): иначе привязка считалась бы свежей, и доброволец мог бы
    # отвязать его мгновенно — без суток задержки, которые защищают от «уберите сына из доверенных».
    TrustedContact.objects.filter(id=contact.id).update(created_at=timezone.now() - timedelta(days=30))
    Loan.objects.bulk_create([Loan(client=gulnara, amount=x.amount, issued_at=x.issued_at + shift)
                              for x in Loan.objects.filter(client=g_acc.owner)])

    # история только из seed_demo (не из прошлых прогонов на исходных героях)
    mapping = {g_acc.id: g_copy, d_acc.id: d_copy, drop.id: s_copy}
    source = (Transfer.objects.filter(Q(sender_account__in=mapping) | Q(recipient_account__in=mapping),
                                      status=Transfer.Status.CONFIRMED, created_at__lte=seeded_at)
              .order_by("created_at"))
    copies = []
    for t in source:
        copies.append(Transfer(
            sender_account=mapping.get(t.sender_account_id) or t.sender_account,
            recipient_account=mapping.get(t.recipient_account_id) or t.recipient_account,
            amount=t.amount, created_at=t.created_at + shift,
            completed_at=(t.completed_at or t.created_at) + shift, status=t.status, signals=t.signals))
    Transfer.objects.bulk_create(copies)

    # паспорт счёта мошенника: счётчики — по сдвинутой истории, графовые признаки — как у исходного счёта
    for p in RecipientPassport.objects.filter(account=drop):
        state = F.new_passport_state()
        for t in copies:
            ts = t.completed_at.timestamp()
            if t.recipient_account_id == s_copy.id:
                F.passport_add_incoming(state, t.sender_account_id, ts, float(t.amount))
            elif t.sender_account_id == s_copy.id:
                F.passport_add_outgoing(state, t.recipient_account_id, ts, float(t.amount))
        RecipientPassport.objects.create(viewer_bank_id=p.viewer_bank_id, account=s_copy, state=state,
                                         graph=dict(p.graph))

    session = DemoSession.objects.create(stage=stage, device_id=device_id[:64], client=gulnara, trusted=daniyar,
                                         scam_account=s_copy)
    # первая сессия после сброса — на экран; условное обновление, чтобы одновременные входы не перезаписали друг друга
    if stage.pinned_id is None and Stage.objects.filter(id=stage.id, pinned=None).update(pinned=session):
        stage.pinned = session
    return session


def join(stage_code: str, device_id: str = "") -> DemoSession:
    stage = Stage.objects.filter(code=stage_code).first()
    if stage is None:
        raise InterventionError("stage_not_found", "Ссылка демо устарела — отсканируйте QR ещё раз", status=404)
    if device_id:
        existing = stage.sessions.filter(device_id=device_id).order_by("-id").first()
        if existing:
            return existing   # тот же телефон перезагрузил страницу — продолжаем его сессию
    with transaction.atomic():
        _make_room(stage)
        session = create_session(stage, device_id)
        transaction.on_commit(lambda: broadcast_stage(stage.id))
    return session


def _make_room(stage: Stage) -> None:
    """Освобождает место для нового входа: завершает самые старые сессии, кроме той, что на экране.

    Сначала — те, где ещё не начали перевод (зритель отсканировал и смотрит): доброволец, которого ведущий
    не успел вывести на экран, к этому моменту обычно уже переводит и уходит под вытеснение последним.
    """
    extra = stage.sessions.count() - MAX_SESSIONS_PER_STAGE + 1
    if extra <= 0:
        return
    own = Transfer.objects.filter(sender_account__owner=OuterRef("client_id"), created_at__gte=OuterRef("created_at"))
    victims = list(stage.sessions.exclude(id=stage.pinned_id).annotate(active=Exists(own))
                   .select_related("scam_account").order_by("active", "id")[:extra])
    if len(victims) < extra:
        raise InterventionError("stage_full", "Слишком много демо-сессий — попросите сбросить демо", status=429)
    ids = [v.id for v in victims]
    for v in victims:
        _delete_session_data(v)
    transaction.on_commit(lambda: [send_session(i, {"type": "ended"}) for i in ids])


def _delete_session_data(session: DemoSession) -> None:
    accounts = [a.id for a in Account.objects.filter(owner__in=[session.client_id, session.trusted_id])] + [
        session.scam_account_id]
    Transfer.objects.filter(Q(sender_account__in=accounts) | Q(recipient_account__in=accounts)).delete()
    owners = [session.client_id, session.trusted_id, session.scam_account.owner_id]
    session.delete()
    Client.objects.filter(id__in=owners).delete()


@transaction.atomic
def reset(stage: Stage) -> int:
    """«Сбросить демо»: удаляет все сессии сцены вместе с копиями. QR остаётся тем же."""
    sessions = list(stage.sessions.select_related("scam_account"))
    ids = [s.id for s in sessions]
    Stage.objects.filter(id=stage.id).update(pinned=None)
    from features import callcenter   # features читает модели сцены — импорт здесь, без цикла

    callcenter.clear(stage)   # ответ колл-центра с прошлого показа не переходит к следующему добровольцу
    for s in sessions:
        _delete_session_data(s)
    transaction.on_commit(lambda: [send_session(i, {"type": "ended"}) for i in ids])
    transaction.on_commit(lambda: broadcast_stage(stage.id))
    return len(ids)


def cleanup(older_than: timedelta) -> int:
    """Удаляет сессии старше заданного срока (на случай, если сброс забыли)."""
    n = 0
    for s in DemoSession.objects.filter(created_at__lt=timezone.now() - older_than).select_related("scam_account"):
        stage_id, sid = s.stage_id, s.id
        with transaction.atomic():
            _delete_session_data(s)
        send_session(sid, {"type": "ended"})
        broadcast_stage(stage_id)
        n += 1
    return n


# --------------------------------------------------------------------------- состояние
def session_for_client(client: Client) -> DemoSession | None:
    return DemoSession.objects.filter(Q(client=client) | Q(trusted=client)).first()


def apply_session_signals(client: Client, signals: dict) -> dict:
    """Сигнал «идёт звонок» для веб-демо приходит с пульта: в браузере его неоткуда взять.

    С флагом recent_call сюда же попадает время с конца последнего звонка сессии («трубку положили»).
    """
    session = DemoSession.objects.filter(client=client).first()
    if session is None:
        return signals
    signals = {k: v for k, v in signals.items() if k != "recent_call_seconds"}   # на сцене время знает сервер
    if session.on_call:
        signals["on_call"] = True
    if session.call_ended_at and not session.on_call and not session.device_call and flag_service.enabled("recent_call"):
        signals = {**signals, "recent_call_seconds": round((timezone.now() - session.call_ended_at).total_seconds())}
    return signals


def llm_policy(client: Client):
    """Контекст запроса клиента: в живом демо к LLM обращается только сессия, выбранная на пульте.

    Остальные вошедшие по QR получают шаблонные причины и заготовленные ответы помощника — тот же путь, что
    при недоступной LLM. Иначе зал израсходует лимит ключа раньше, чем дойдёт очередь до добровольца.
    """
    if not settings.STAGE_LLM_PINNED_ONLY:
        return nullcontext()
    session = DemoSession.objects.filter(client=client).select_related("stage").first() if client else None
    if session is None or session.stage.pinned_id == session.id:
        return nullcontext()
    return llm_blocked("демо-сессия не выбрана на пульте — LLM оставлена сессии на экране сцены")


def on_screen(client_ids: set[int]) -> bool:
    """Относится ли кто-то из клиентов к сессии, выбранной на пульте (герои сессии или владелец счёта мошенника)."""
    return DemoSession.objects.filter(
        Q(client__in=client_ids) | Q(trusted__in=client_ids) | Q(scam_account__owner__in=client_ids),
        stage__pinned=F_("id")).exists()


def latest_transfer(session: DemoSession) -> Transfer | None:
    """Последний перевод добровольца в этой сессии. Скопированная история героя (она вся раньше входа) не в счёт:
    иначе до начала перевода экран сцены показывал бы старый перевод Данияру без оценки риска."""
    return (Transfer.objects.select_related("sender_account", "recipient_account__bank", "recipient_account__owner")
            .filter(sender_account__owner=session.client_id, created_at__gte=session.created_at)
            .order_by("-created_at").first())


def _ledger_view(session: DemoSession, transfer: Transfer | None) -> dict:
    records = []
    if transfer is not None:
        t_hash = hashing.transfer_hash(transfer.id)
        outbox = {r.payload.get("response_hash"): r for r in
                  LedgerOutbox.objects.filter(kind="record_warning", payload__transfer_hash=t_hash)}
        ev = WarningEvidence.objects.filter(transfer=transfer).first()
        for r in (ev.responses if ev else []):
            row = outbox.get(r.get("response_hash"))
            records.append({"response": r["response"], "timestamp": r["timestamp"], "transfer_hash": t_hash,
                            "status": row.status if row else "pending", "tx_id": row.tx_id if row else ""})
    acc_hash = hashing.account_hash(session.scam_account.number)
    flag_rows = LedgerOutbox.objects.filter(kind="flag_account", payload__account_hash=acc_hash).order_by("id")
    flags = [{"reason": r.payload.get("reason", ""), "status": r.status, "tx_id": r.tx_id,
              "at": r.created_at.isoformat()} for r in flag_rows]
    known = KnownFlag.objects.filter(account_hash=acc_hash).exists()
    return {"records": records, "account_hash": acc_hash, "flagged": known or bool(flags), "flags": flags}


def _flag_rows(session: DemoSession):
    acc_hash = hashing.account_hash(session.scam_account.number)
    return LedgerOutbox.objects.filter(kind="flag_account", payload__account_hash=acc_hash).order_by("id")


def second_act_transfer(session: DemoSession) -> Transfer | None:
    """Перевод второго акта: на счёт мошенника этой сессии от клиента другого банка."""
    return (Transfer.objects.select_related("sender_account__owner", "sender_account__bank",
                                            "recipient_account__bank", "recipient_account__owner")
            .filter(recipient_account=session.scam_account_id, sender_account__number=AIDOS_ACCOUNT)
            .order_by("-created_at").first())


def _second_act_view(session: DemoSession, lang: str) -> dict | None:
    t = second_act_transfer(session)
    if t is None:
        return None
    data = present_transfer(t, lang)
    acc_hash = hashing.account_hash(session.scam_account.number)
    # в локальной копии отметок банк записан кодом («A») или MSP («Org1MSP») — смотря откуда пришла отметка
    names = {}
    for bank_id, msp, name in Bank.objects.values_list("code", "msp_id", "name"):
        names[bank_id], names[msp] = name, name
    flagged_by = sorted({names.get(f.bank_id_code, f.bank_id_code)
                         for f in KnownFlag.objects.filter(account_hash=acc_hash)})
    return {
        "sender": {"name": t.sender_account.owner.full_name, "bank": t.sender_account.bank.name},
        "amount": data["amount"], "status": data["status"], "risk": data["risk"],
        "from_ledger": "LEDGER_FLAG" in [r["code"] for r in t.reasons],
        "flagged_by": flagged_by,
    }


_SECOND_ACT_LOCK = 0x5AB2   # пространство ключей advisory-блокировок PostgreSQL для второго акта


@transaction.atomic
def second_act(stage: Stage) -> Transfer:
    """Второй акт с пульта: клиент Банка Б переводит на счёт мошенника выбранной сессии.

    Его банк этот счёт раньше не видел — отметка приходит из межбанковского реестра. Перевод только проверяется
    (деньги не уходят). Повторное нажатие возвращает тот же перевод.
    """
    # двойное нажатие «Акт 2»: второй запрос ждёт первый и возвращает его перевод. Блокируется только второй
    # акт, а не строка сцены: проверка ходит в реестр и к LLM (до 10 с), сброс и выбор сессии не должны ждать
    if connection.vendor == "postgresql":
        with connection.cursor() as c:
            c.execute("SELECT pg_advisory_xact_lock(%s, %s)", [_SECOND_ACT_LOCK, stage.id])
    stage = Stage.objects.get(id=stage.id)
    session = pinned_session(stage)
    existing = second_act_transfer(session)
    if existing is not None:
        return existing
    sender = Account.objects.select_related("owner").filter(number=AIDOS_ACCOUNT).first()
    if sender is None:
        raise InterventionError("demo_not_seeded", "Демо-данные не загружены (manage.py seed_demo)", status=503)
    rows = list(_flag_rows(session))
    if not rows:
        raise InterventionError("not_flagged", "Счёт ещё не помечен: сначала отказ доверенного лица или "
                                               "«Сообщить о мошенничестве» в первом акте", status=409)
    if get_ledger() is not None and not any(r.status == LedgerOutbox.Status.DONE for r in rows):
        if not settings.LEDGER_SYNC:
            # отметка могла зависнуть в очереди после сбоя реестра; не on_commit — транзакция откатится по 409
            ledger_service.kick_outbox()
        # показываем настоящее чтение из реестра, а не локальную копию: ждём, пока отметка попадёт в блок
        raise InterventionError("flag_pending", "Отметка ещё записывается в реестр — повторите через пару секунд",
                                status=409)
    transfer, _ = check_transfer(sender.owner, session.scam_account.number, SECOND_ACT_AMOUNT, dict(SECOND_ACT_SIGNALS))
    return transfer


def session_snapshot(session: DemoSession, lang: str) -> dict:
    t = latest_transfer(session)
    data = present_transfer(t, lang) if t else None
    if data is not None:
        data["assistant_messages"] = [{"role": m.role, "text": m.text, "provider": m.provider,
                                       "at": m.created_at.isoformat()} for m in t.assistant_messages.all()]
    acc = Account.objects.filter(owner=session.client_id).order_by("id").first()
    return {
        "id": session.id,
        "created_at": session.created_at.isoformat(),
        "on_call": session.on_call,
        "call_ended_at": session.call_ended_at.isoformat() if session.call_ended_at else None,
        "device": {"native": session.device_native, "on_call": session.device_call,
                   "since": session.device_call_at.isoformat() if session.device_call_at else None},
        "client": {"name": session.client.full_name, "balance": str(acc.balance) if acc else "0"},
        "trusted": {"name": session.trusted.full_name},
        "scam_account": session.scam_account.number,
        "transfer": data,
        "ledger": _ledger_view(session, t),
        "second_act": _second_act_view(session, lang),
    }


def stage_state(stage: Stage) -> dict:
    stage.refresh_from_db()
    sessions = list(stage.sessions.select_related("client", "trusted", "scam_account"))
    pinned = next((s for s in sessions if s.id == stage.pinned_id), None)
    return {
        "code": stage.code,
        "lang": stage.lang,
        "join_path": f"/demo/{stage.code}",
        "public_url": stage.public_url or settings.STAGE_PUBLIC_URL,
        "view": stage.view,
        "sound": stage.sound,
        "flags": flag_service.values(),
        **_feature_state(stage),
        "sessions": [{"id": s.id, "created_at": s.created_at.isoformat(), "on_call": s.on_call,
                      "device_native": s.device_native, "device_call": s.device_call,
                      "pinned": s.id == stage.pinned_id} for s in sessions],
        "pinned": session_snapshot(pinned, stage.lang) if pinned else None,
    }


def _feature_state(stage: Stage) -> dict:
    """Состояние новых функций для пульта и экрана сцены — только тех, чей флаг включён."""
    extra = {}
    if flag_service.enabled("call_banner"):
        from features import callcenter   # features читает модели сцены — импорт здесь, без цикла

        extra["callcenter"] = callcenter.stage_status(stage)
    if flag_service.enabled("shadow_mode"):
        from features import shadow

        extra["shadow"] = shadow.stage_view(stage)
    if flag_service.enabled("fake_shop"):
        from features import scenario

        extra["scenario"] = scenario.stage_view(stage)
    if flag_service.enabled("recipient_guard"):
        extra["recipient_guard"] = True   # пульт показывает ссылку «войти владельцем счёта-получателя»
    return extra


def notify_stage_sessions(stage: Stage) -> None:
    """Попросить все телефоны сцены перечитать своё состояние (настройка, общая для сцены, изменилась)."""
    for session_id in stage.sessions.values_list("id", flat=True):
        send_session(session_id, {"type": "changed"})


def pinned_session(stage: Stage) -> DemoSession:
    session = DemoSession.objects.select_related("client", "trusted", "scam_account").filter(id=stage.pinned_id).first()
    if session is None:
        raise InterventionError("no_session", "Ещё никто не зашёл по QR", status=409)
    return session


def set_on_call(stage: Stage, on_call: bool) -> DemoSession:
    session = pinned_session(stage)
    if session.on_call and not on_call:
        session.call_ended_at = timezone.now()   # «трубку положили»
    session.on_call = on_call
    session.save(update_fields=["on_call", "call_ended_at"])
    if on_call and flag_service.enabled("fake_shop"):
        from features import scenario   # звонок начался — сценарий «без звонка» больше не действует

        scenario.clear(session)
        transaction.on_commit(lambda: send_session(session.id, {"type": "changed"}))
    transaction.on_commit(lambda: send_session(session.id, {"type": "signals", "on_call": on_call}))
    transaction.on_commit(lambda: broadcast_stage(stage.id))
    return session


def report_device_signals(client: Client, on_call: bool) -> DemoSession:
    """Телефон с приложением сам сообщает о настоящем звонке (нативный модуль Android) — пульт и экран видят это сразу.

    Пишется только при смене значения: телефон повторяет сигнал при каждом возврате в приложение.
    """
    session = DemoSession.objects.filter(client=client).first()
    if session is None:
        raise InterventionError("session_ended", "Демо-сессия завершена", status=404)
    if session.device_native and session.device_call == on_call:
        return session
    session.device_native = True
    if session.device_call != on_call:
        if session.device_call and not on_call:
            session.call_ended_at = timezone.now()   # настоящий звонок закончился
        session.device_call = on_call
        session.device_call_at = timezone.now() if on_call else None
    session.save(update_fields=["device_native", "device_call", "device_call_at", "call_ended_at"])
    stage_id = session.stage_id
    transaction.on_commit(lambda: broadcast_stage(stage_id))
    return session


def respond_as_trusted(stage: Stage, decision: str) -> TrustedRequest:
    session = pinned_session(stage)
    req = (TrustedRequest.objects.filter(trusted=session.trusted, status=TrustedRequest.Status.PENDING)
           .order_by("-id").first())
    if req is None:
        raise InterventionError("request_not_found", "Нет запроса доверенному лицу, ждущего ответа", status=409)
    return trusted_respond(session.trusted, req.id, decision)


def pin(stage: Stage, session_id: int) -> None:
    if not stage.sessions.filter(id=session_id).exists():
        raise InterventionError("session_not_found", "Сессия не найдена", status=404)
    previous = stage.pinned_id
    stage.pinned_id = session_id
    stage.save(update_fields=["pinned"])
    transaction.on_commit(lambda: broadcast_stage(stage.id))
    if previous != session_id:
        # зеркало экрана ведёт только телефон сессии «на экране»
        if previous:
            transaction.on_commit(lambda: send_session(previous, {"type": "mirror", "on": False}))
        transaction.on_commit(lambda: send_session(session_id, {"type": "mirror", "on": True}))


# --------------------------------------------------------------------------- зеркало экрана добровольца
# Телефон сессии «на экране» записывает изменения своей страницы (rrweb) и шлёт их пачками по WebSocket;
# экран сцены собирает из них живую копию экрана. Видео не передаётся — только изменения разметки.
MIRROR_MAX_EVENTS = 500   # в одной пачке; больше — не наш клиент


def mirror_on(session_id: int) -> bool:
    return Stage.objects.filter(pinned_id=session_id).exists()


def request_mirror_snapshot(stage_id: int) -> None:
    """Попросить телефон сессии «на экране» прислать кадр целиком (экран сцены открыли или переподключили)."""
    pinned = Stage.objects.filter(id=stage_id).values_list("pinned_id", flat=True).first()
    if pinned:
        send_session(pinned, {"type": "mirror-refresh"})


def forward_mirror(stage_id: int, session_id: int, events: list) -> None:
    _send(mirror_group(stage_id), {"type": "push", "payload": {"type": "mirror", "session_id": session_id,
                                                             "events": events}})


# --------------------------------------------------------------------------- рассылка по WebSocket
def stage_group(stage_id: int) -> str:
    return f"stage-{stage_id}"


def mirror_group(stage_id: int) -> str:
    """Подписчики потока зеркала: только экраны сцены (см. StageConsumer)."""
    return f"stage-{stage_id}-mirror"


def session_group(session_id: int) -> str:
    return f"session-{session_id}"


def _send(group: str, message: dict) -> None:
    """Никогда не бросает: недоступность Redis не должна ломать перевод — клиенты подстрахованы опросом."""
    try:
        from channels.layers import get_channel_layer

        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(group, message)
    except Exception as e:  # noqa: BLE001
        log.warning("рассылка в %s не удалась: %s", group, e)


def send_session(session_id: int, payload: dict) -> None:
    _send(session_group(session_id), {"type": "push", "payload": payload})


def broadcast_stage(stage_id: int) -> None:
    stage = Stage.objects.filter(id=stage_id).first()
    if stage is None or not settings.CHANNEL_LAYERS:
        return
    _send(stage_group(stage_id), {"type": "push", "payload": {"type": "state", "state": stage_state(stage)}})


def broadcast_flags() -> None:
    """Флаг переключили на пульте: экраны сцены и пульты получают новое состояние, телефоны — свои флаги."""
    if not settings.CHANNEL_LAYERS:
        return
    client_flags = flag_service.client_values()
    for stage_id in Stage.objects.values_list("id", flat=True):
        broadcast_stage(stage_id)
    for session_id in DemoSession.objects.values_list("id", flat=True):
        send_session(session_id, {"type": "flags", "flags": client_flags})


def notify_client_change(client_ids: set[int]) -> None:
    """Что-то изменилось у клиентов сессии (перевод, ассистент, доверенное лицо, реестр) — обновить пульт и телефоны."""
    sessions = DemoSession.objects.filter(Q(client__in=client_ids) | Q(trusted__in=client_ids)
                                          | Q(scam_account__owner__in=client_ids)).values_list("id", "stage_id")
    for session_id, stage_id in sessions:
        send_session(session_id, {"type": "changed"})
        broadcast_stage(stage_id)
