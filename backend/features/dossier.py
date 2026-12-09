"""B2. «Досье спора» (флаг dispute_dossier): одна страница для печати по переводу, который Sabyr остановил
или о котором предупредил.

Что в досье: что именно показали клиенту (риск, схема, причины на двух языках), что клиент ответил помощнику,
решение доверенного лица, времена, записи Fabric (транзакция и блок) и проверка: хэши, заново посчитанные из
хранимых в банке текстов, совпадают с тем, что прямо сейчас лежит в реестре.

Только настоящие данные перевода демо-сессии; ничего не дописывается. Проверку хэшей делает тот же код, что и
квитанция для зала (`stage.proof`).
"""
from __future__ import annotations

from bank.models import Transfer
from intervention.schemes import scheme_info
from ledgerclient.models import LedgerOutbox, WarningEvidence
from stage import proof
from stage.bank import _mask, _short_name
from stage.models import DemoSession, Stage
from trusted.models import TrustedRequest

from . import ledger_blocks


def _session_for(stage: Stage, transfer: Transfer) -> DemoSession | None:
    """Досье — только по переводу, который доброволец сессии этой сцены сделал после входа. Залитая история и
    второй акт (клиент другого банка: его доказательства хранит Банк Б) сюда не попадают."""
    session = stage.sessions.filter(client_id=transfer.sender_account.owner_id).first()
    if session is None or transfer.created_at < session.created_at:
        return None
    return session


def build(stage: Stage, transfer_id, lang: str = "ru") -> dict | None:
    transfer = (Transfer.objects.select_related("sender_account__owner", "sender_account__bank",
                                                "recipient_account__bank")
                .filter(id=transfer_id).first())
    if transfer is None or _session_for(stage, transfer) is None:
        return None
    ev = WarningEvidence.objects.filter(transfer=transfer).first()
    checked = proof.build(ev.transfer_hash) if ev else None
    request = TrustedRequest.objects.select_related("trusted").filter(transfer=transfer).first()

    # записи реестра: транзакция из очереди backend, блок — из потока событий шлюза
    tx_by_response = {}
    if ev:
        for row in LedgerOutbox.objects.filter(kind="record_warning", payload__transfer_hash=ev.transfer_hash):
            tx_by_response[row.payload.get("response_hash")] = row
    blocks = ledger_blocks.by_tx() if tx_by_response else {}
    records = []
    for i, r in enumerate(ev.responses if ev else []):
        row = tx_by_response.get(r.get("response_hash"))
        entry = checked["entries"][i] if checked and i < len(checked["entries"]) else {}
        tx_id = (row.tx_id if row else "") or entry.get("tx_id", "")
        records.append({"response": r["response"], "timestamp": r["timestamp"], "hash": entry.get("hash", ""),
                        "status": row.status if row else "pending", "tx_id": tx_id, "block": blocks.get(tx_id),
                        "in_ledger": bool(entry.get("in_ledger"))})

    return {
        "transfer_id": str(transfer.id),
        "created_at": transfer.created_at.isoformat(),
        "completed_at": transfer.completed_at.isoformat() if transfer.completed_at else None,
        "status": transfer.status,
        "amount": str(transfer.amount),
        "client": {"name": _short_name(transfer.sender_account.owner.full_name), "bank": transfer.sender_account.bank.name},
        "recipient": {"account": _mask(transfer.recipient_account.number), "bank": transfer.recipient_account.bank.name},
        "shown": {
            # время показа — из сохранённого доказательства; нет доказательства — предупреждения не было
            "warned": ev is not None,
            "at": (ev.warning.get("shown_at") if ev else None) or transfer.created_at.isoformat(), "score": transfer.risk_score, "level": transfer.risk_level,
            "scheme": scheme_info(transfer.scheme, lang)["title"],
            "reasons": [{"code": r["code"], "ru": r["ru"], "kz": r["kz"], "source": r.get("source", "template"),
                         "rule": bool(r.get("rule"))} for r in transfer.reasons],
        },
        "dialogue": [{"role": m.role, "text": m.text, "at": m.created_at.isoformat(), "provider": m.provider}
                     for m in transfer.assistant_messages.all()],
        "trusted": ({"name": _short_name(request.trusted.full_name), "status": request.status,
                     "asked_at": request.created_at.isoformat(),
                     "responded_at": request.responded_at.isoformat() if request.responded_at else None}
                    if request else None),
        "records": records,
        "check": ({"transfer_hash": checked["transfer_hash"], "bank": checked["bank"], "msp_id": checked["msp_id"],
                   "ledger_status": checked["ledger"]["status"], "warning_hash": checked["warning_hash"],
                   "ledger_warning_hash": checked["ledger"]["warning_hash"],
                   "warning_matches": checked["warning_matches"], "verified": checked["verified"]}
                  if checked else None),
    }
