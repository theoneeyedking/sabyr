"""Квитанция-доказательство для жюри: запись реестра совпадает с тем, что показали клиенту.

Любой в зале открывает квитанцию по QR с экрана сцены. Сервер берёт исходные тексты предупреждения и ответов
(они хранятся в банке, WarningEvidence), заново считает их хэши и сверяет с записью, которую прямо сейчас
читает из Hyperledger Fabric. Чтобы было видно, зачем это нужно, квитанция показывает и «подделку»: если банк
задним числом поменяет в предупреждении хотя бы одно число, хэш перестанет совпадать с реестром.

Открыто только для переводов демо-сессий живого демо (синтетические копии героев): в настоящем банке такая
квитанция выдаётся клиенту и сторонам спора, а не всем.
"""
from __future__ import annotations

import copy

from bank.models import Bank
from intervention.schemes import scheme_info
from ledgerclient import hashing
from ledgerclient.client import LedgerUnavailable, get_ledger
from ledgerclient.models import WarningEvidence

from .models import DemoSession


def _short(h: str) -> str:
    return f"{h[:12]}…{h[-6:]}" if h else ""


def _tampered(warning: dict) -> dict:
    """Та же запись с одним изменённым числом — как если бы банк «подправил» её после спора."""
    fake = copy.deepcopy(warning)
    was = warning.get("risk_score")
    fake["risk_score"] = 5 if was != 5 else 6
    return {"field": "risk_score", "was": was, "now": fake["risk_score"],
            "hash": hashing.payload_hash("warning", fake)}


def build(transfer_hash: str) -> dict | None:
    ev = (WarningEvidence.objects.select_related("transfer__sender_account")
          .filter(transfer_hash=transfer_hash).first())
    if ev is None or not DemoSession.objects.filter(client_id=ev.transfer.sender_account.owner_id).exists():
        return None
    bank_code = ev.transfer.sender_account.bank_id
    warning_hash = hashing.payload_hash("warning", ev.warning)
    responses = [{"response": r["response"], "timestamp": r["timestamp"],
                  "hash": hashing.payload_hash("response", {"response": r["response"], "timestamp": r["timestamp"]})}
                 for r in ev.responses]

    ledger_status, record = "unavailable", None
    client = get_ledger()
    if client is not None:
        try:
            record = client.get_warning(bank_code, transfer_hash)
            ledger_status = "ok" if record else "pending"
        except LedgerUnavailable:
            ledger_status = "unavailable"

    in_ledger = {}
    if record:
        for e in record.get("entries") or []:
            in_ledger[e.get("clientResponseHash")] = e
    entries = []
    for r in responses:
        e = in_ledger.get(r["hash"])
        entries.append({"response": r["response"], "timestamp": r["timestamp"], "hash": _short(r["hash"]),
                        "in_ledger": e is not None, "recorded_at": (e or {}).get("recordedAt", ""),
                        "tx_id": (e or {}).get("txId", "")})
    warning_matches = bool(record) and record.get("warningHash") == warning_hash
    tamper = _tampered(ev.warning)
    bank = Bank.objects.filter(code=bank_code).first()
    return {
        "transfer_hash": transfer_hash,
        "bank": bank.name if bank else bank_code,
        "msp_id": (record or {}).get("bankId") or (bank.msp_id if bank else ""),
        "warning": {**{k: ev.warning.get(k) for k in ("risk_score", "risk_level", "scheme", "reasons", "shown_at")},
                    "scheme_title": scheme_info(ev.warning.get("scheme") or "unknown", "ru")["title"]},
        "warning_hash": _short(warning_hash),
        "ledger": {"status": ledger_status, "warning_hash": _short((record or {}).get("warningHash", ""))},
        "entries": entries,
        "verified": warning_matches and bool(entries) and all(e["in_ledger"] for e in entries),
        "warning_matches": warning_matches,
        "tamper": {**tamper, "hash": _short(tamper["hash"]),
                   "matches": bool(record) and record.get("warningHash") == tamper["hash"]},
    }
