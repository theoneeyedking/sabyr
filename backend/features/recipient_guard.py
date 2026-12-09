"""E3. Sabyr для получателя (флаг recipient_guard): предупреждение владельцу счёта, который выглядит транзитным.

Тем же паспортом счёта, по которому Sabyr останавливает перевод отправителя, банк может предупредить и
владельца счёта: молодого человека, который «отдал карту за подработку» и не знает, что по статье 232-1 УК РК
за это отвечает он сам. Признаки — те же правила, что и в причинах риска (`sabyr_ml.reasons`): всплеск
входящих на новый счёт, много незнакомых отправителей, быстрый вывод. Языковая модель не участвует.

«Сообщить в банк» ничего никуда не отправляет: запись остаётся в базе стенда и видна в кабинете банка.
"""
from __future__ import annotations

from django.utils import timezone

from bank.models import Account, Client
from ledgerclient import hashing
from risk.services import recipient_features
from sabyr_ml.reasons import REASONS

from .models import RecipientReport

# какие причины из общего набора означают «счёт похож на транзитный» — и как сказать о них владельцу счёта
SIGNS = {
    "INBOUND_BURST": {"ru": "За сутки на ваш новый счёт пришло необычно много переводов",
                      "kz": "Бір тәулікте жаңа шотыңызға әдеттен тыс көп аударым түсті"},
    "MANY_STRANGERS": {"ru": "Деньги присылают люди, которые не связаны ни с вами, ни друг с другом",
                       "kz": "Ақшаны сізбен де, бір-бірімен де байланысы жоқ адамдар жіберіп жатыр"},
    "FAST_CASHOUT": {"ru": "Деньги уходят со счёта сразу после поступления",
                     "kz": "Ақша шотқа түскен бойда бірден шығарылып жатыр"},
}
NEED = 2   # одного признака мало: у магазина или репетитора тоже много незнакомых отправителей


def _signs(account: Account) -> tuple[list[str], dict]:
    feats = recipient_features(account.bank_id, account, timezone.now().timestamp(), False)
    return [code for code in SIGNS if REASONS[code][1](feats)], feats


def status(client: Client, lang: str = "ru") -> dict:
    """Что показать владельцу счёта. `show` — предупреждать ли; после сообщения в банк — `reported`."""
    account = client.main_account
    if account is None:
        return {"show": False}
    report = RecipientReport.objects.filter(account=account).first()
    codes, feats = _signs(account)
    if len(codes) < NEED and report is None:
        return {"show": False}
    return {
        "show": True,
        "signs": [{"code": c, "text": SIGNS[c].get(lang, SIGNS[c]["ru"])} for c in codes],
        "incoming_24h": int(feats["r_in_24h"]),
        "senders": int(feats["r_unique_senders"]),
        "reported_at": report.created_at.isoformat() if report else None,
        "source": "rules",
    }


def report(client: Client) -> dict:
    """«Это не мои операции»: запись для банка. Повторное нажатие новой записи не создаёт."""
    account = client.main_account
    if account is None:
        return {"show": False}
    codes, feats = _signs(account)
    _, created = RecipientReport.objects.get_or_create(account=account, defaults={"detail": {
        "signs": codes, "incoming_24h": int(feats["r_in_24h"]), "senders": int(feats["r_unique_senders"])}})
    if created:
        from stage import services as stage_services   # кабинет банка на экране сцены обновится сразу

        stage_services.notify_client_change({client.id})
    return status(client, client.lang)


def cabinet(stage) -> list[dict]:
    """Сообщения владельцев счетов этой сцены — для кабинета банка."""
    rows = (RecipientReport.objects.filter(account__demo_session__stage=stage)
            .select_related("account").order_by("-created_at"))
    from stage.bank import _mask   # в кабинете номера счетов — только с маской

    return [{"account": _mask(r.account.number), "hash": hashing.account_hash(r.account.number),
             "at": r.created_at.isoformat(), "signs": r.detail.get("signs", []),
             "incoming_24h": r.detail.get("incoming_24h"), "senders": r.detail.get("senders")} for r in rows]


def demo_owner(stage):
    """Владелец счёта-получателя выбранной сессии — им на телефоне ведущего входят по ссылке с пульта."""
    from stage import services as stage_services

    session = stage_services.pinned_session(stage)
    return session, session.scam_account.owner
