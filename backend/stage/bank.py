"""Кабинет банка (/stage/bank.html): что видит антифрод-служба во время живого демо.

Только реальные события стенда: переводы текущих демо-сессий (в том числе второй акт), ответы клиентов помощнику,
решения доверенных лиц и отметки счетов в реестре. Ничего не выдумывается и не подставляется; после
«Сбросить демо» сессии удаляются — лента и счётчики обнуляются вместе с ними.
"""
from __future__ import annotations

from decimal import Decimal

from bank.models import Bank, Transfer
from intervention.schemes import scheme_info
from ledgerclient import hashing
from ledgerclient.models import KnownFlag, LedgerOutbox, WarningEvidence

from .models import Stage

STOPPED = (Transfer.Status.CANCELLED, Transfer.Status.DECLINED)
PAUSED = (Transfer.Status.COOLDOWN, Transfer.Status.WARNED)
FEED_LIMIT = 40


def _short_name(full_name: str) -> str:
    """«Гульнара Сейткали» → «Гульнара С.»: в кабинете — как в выписке, без полной фамилии."""
    parts = full_name.split()
    return f"{parts[0]} {parts[1][0]}." if len(parts) > 1 else full_name


def _mask(number: str) -> str:
    return f"{number[:4]} •••• {number[-4:]}"


def _bank_names() -> dict[str, str]:
    names = {}
    for code, msp, name in Bank.objects.values_list("code", "msp_id", "name"):
        names[code], names[msp] = name, name
    return names


def bank_feed(stage: Stage, lang: str = "ru") -> dict:
    sessions = list(stage.sessions.select_related("client", "trusted", "scam_account"))
    by_scam = {s.scam_account_id: s for s in sessions}
    # у копии счёта мошенника есть залитая история поступлений — в ленту идут только переводы, сделанные
    # в самой сессии (после её создания)
    transfers = [
        t for t in Transfer.objects.filter(recipient_account__in=list(by_scam))
        .select_related("sender_account__owner", "sender_account__bank", "recipient_account")
        .prefetch_related("assistant_messages").order_by("-created_at")
        if t.created_at >= by_scam[t.recipient_account_id].created_at]
    evidence = {e.transfer_id: e for e in WarningEvidence.objects.filter(transfer__in=transfers)}
    names = _bank_names()

    rows = []
    for t in transfers:
        session = by_scam[t.recipient_account_id]
        own = t.sender_account.owner_id == session.client_id          # первый акт; иначе — клиент другого банка
        messages = list(t.assistant_messages.all())
        replies = [m.text for m in messages if m.role == "user"]
        request = getattr(t, "trusted_request", None)
        ev = evidence.get(t.id)
        rows.append({
            "id": str(t.id), "at": t.created_at.isoformat(), "act": 1 if own else 2,
            "on_screen": session.id == stage.pinned_id,
            "client": _short_name(t.sender_account.owner.full_name), "bank": t.sender_account.bank.name,
            "amount": str(t.amount), "status": t.status,
            "risk": {"score": t.risk_score, "level": t.risk_level},
            "scheme": scheme_info(t.scheme, lang)["title"],
            "reasons": [{"code": r["code"], "text": r[lang], "source": r.get("source", "template"),
                         **({"rule": True} if r.get("rule") else {})} for r in t.reasons],
            # что клиент ответил помощнику: первая реплика и сколько их всего
            "client_reply": replies[0] if replies else "", "client_replies": len(replies),
            "assistant_turns": sum(1 for m in messages if m.role == "assistant"),
            "trusted": ({"name": _short_name(request.trusted.full_name), "status": request.status,
                         "at": request.responded_at.isoformat() if request.responded_at else None}
                        if request else None),
            # квитанция: отпечаток предупреждения в реестре (страница /stage/proof.html?h=…)
            "proof": ev.transfer_hash if ev else "",
            "ledger_records": len(ev.responses) if ev else 0,
        })

    stopped = [t for t in transfers if t.status in STOPPED]
    counters = {
        "checked": len(transfers),
        "stopped": len(stopped),
        "paused": sum(1 for t in transfers if t.status in PAUSED),
        "passed": sum(1 for t in transfers if t.status in (Transfer.Status.CONFIRMED, Transfer.Status.ALLOWED)),
        "saved": str(sum((t.amount for t in stopped), Decimal("0"))),
        "sessions": len(sessions),
    }

    # Помеченные счета: кто пометил (запись в реестре) и кто увидел отметку при проверке своего перевода
    accounts = []
    for s in sessions:
        acc_hash = hashing.account_hash(s.scam_account.number)
        marks = [{"bank": r.bank.name, "reason": scheme_info(r.payload.get("reason", ""), lang)["title"],
                  "status": r.status, "tx_id": r.tx_id, "at": r.created_at.isoformat()}
                 for r in LedgerOutbox.objects.filter(kind="flag_account", payload__account_hash=acc_hash)
                 .select_related("bank").order_by("id")]
        if not marks:
            marks = [{"bank": names.get(f.bank_id_code, f.bank_id_code), "reason": scheme_info(f.reason, lang)["title"],
                      "status": "done", "tx_id": "", "at": f.flagged_at.isoformat()}
                     for f in KnownFlag.objects.filter(account_hash=acc_hash)]
        if not marks:
            continue
        seen = [{"bank": t.sender_account.bank.name, "at": t.created_at.isoformat(), "risk": t.risk_score,
                 "amount": str(t.amount)}
                for t in transfers if t.recipient_account_id == s.scam_account_id
                and any(r["code"] == "LEDGER_FLAG" for r in t.reasons)]
        accounts.append({"account": _mask(s.scam_account.number), "hash": acc_hash, "on_screen": s.id == stage.pinned_id,
                         "marks": marks, "seen_by": seen,
                         "stopped": sum(1 for t in transfers if t.recipient_account_id == s.scam_account_id
                                        and t.status in STOPPED)})
    accounts.sort(key=lambda a: a["marks"][0]["at"], reverse=True)

    return {"code": stage.code, "lang": lang, "counters": counters, "feed": rows[:FEED_LIMIT],
            "feed_total": len(rows), "accounts": accounts}
