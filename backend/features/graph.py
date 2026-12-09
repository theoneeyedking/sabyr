"""E5. Граф связей в кабинете банка (флаг bank_graph): кто переводил на счёт и куда деньги ушли дальше.

Только данные стенда: переводы на счёт получателя сессии, которая сейчас на экране, и с него. Часть из них —
синтетическая история счёта, залитая вместе с демо-данными (в ответе у таких рёбер `seeded: true`, в кабинете
они подписаны), часть — настоящие переводы зала: попытка добровольца, второй акт. Придуманных узлов нет.
Раскладку считает страница кабинета; сервер отдаёт только узлы и рёбра.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.db.models import Q

from bank.models import Transfer
from ledgerclient.models import KnownFlag
from stage.models import Stage

MAX_SIDE = 9   # сколько отправителей и сколько получателей показываем; остальные сворачиваются в «ещё N»

_STOPPED = {Transfer.Status.CANCELLED, Transfer.Status.DECLINED}
_DONE = Transfer.Status.CONFIRMED


def cabinet(stage: Stage) -> dict | None:
    from stage.bank import _mask, _short_name

    session = stage.sessions.select_related("scam_account__bank", "scam_account__owner").filter(id=stage.pinned_id).first()
    if session is None:
        return None
    drop = session.scam_account
    transfers = (Transfer.objects.select_related("sender_account__bank", "sender_account__owner",
                                                 "recipient_account__bank", "recipient_account__owner")
                 .filter(Q(recipient_account=drop) | Q(sender_account=drop)).order_by("created_at"))

    # ребро — пара счетов в одном направлении и с одним исходом: «дошло», «остановлено», «на проверке»
    edges: dict[tuple, dict] = {}
    accounts = {drop.id: drop}
    for t in transfers:
        inbound = t.recipient_account_id == drop.id
        other = t.sender_account if inbound else t.recipient_account
        accounts[other.id] = other
        state = "done" if t.status == _DONE else "stopped" if t.status in _STOPPED else "pending"
        seeded = t.created_at < session.created_at
        key = (other.id, inbound, state, seeded)
        e = edges.setdefault(key, {"from": other.id if inbound else drop.id, "to": drop.id if inbound else other.id,
                                   "state": state, "seeded": seeded, "count": 0, "sum": Decimal("0"), "at": None})
        e["count"] += 1
        e["sum"] += t.amount
        e["at"] = t.created_at.isoformat()

    # при большом числе соседей оставляем живые (не из заготовленной истории) и самые крупные
    def keep(inbound: bool) -> tuple[set[int], int]:
        weight: dict[int, tuple] = defaultdict(lambda: (0, Decimal("0")))
        for (other, inb, _state, seeded), e in edges.items():
            if inb == inbound:
                live, total = weight[other]
                weight[other] = (max(live, 0 if seeded else 1), total + e["sum"])
        ranked = sorted(weight, key=lambda a: weight[a], reverse=True)
        return set(ranked[:MAX_SIDE]), max(0, len(ranked) - MAX_SIDE)

    senders, more_in = keep(True)
    receivers, more_out = keep(False)
    shown_edges = [e for (other, inb, _s, _sd), e in edges.items() if other in (senders if inb else receivers)]

    flagged = set(KnownFlag.objects.filter(account__in=accounts).values_list("account_id", flat=True))
    people = {session.client_id: "victim"}
    nodes = []
    for acc_id in {drop.id} | senders | receivers:
        acc = accounts[acc_id]
        role = "drop" if acc_id == drop.id else people.get(acc.owner_id) or ("in" if acc_id in senders else "out")
        if acc_id in senders and acc_id in receivers and acc_id != drop.id:
            role = "both"
        name = acc.display_name or (acc.owner.full_name if acc.owner_id else "")
        nodes.append({"id": acc_id, "role": role, "account": _mask(acc.number), "name": _short_name(name) if name else "",
                      "bank": acc.bank.name, "flagged": acc_id in flagged})
    return {
        "account": _mask(drop.number), "nodes": nodes,
        "edges": [{**e, "sum": str(e["sum"])} for e in shown_edges],
        "more_in": more_in, "more_out": more_out,
        "totals": {
            "in_count": sum(e["count"] for (o, inb, s, _), e in edges.items() if inb and s == "done"),
            "in_sum": str(sum((e["sum"] for (o, inb, s, _), e in edges.items() if inb and s == "done"), Decimal("0"))),
            "out_sum": str(sum((e["sum"] for (o, inb, s, _), e in edges.items() if not inb and s == "done"), Decimal("0"))),
            "stopped_count": sum(e["count"] for (o, inb, s, _), e in edges.items() if inb and s == "stopped"),
            "stopped_sum": str(sum((e["sum"] for (o, inb, s, _), e in edges.items() if inb and s == "stopped"), Decimal("0"))),
            "senders": len({o for (o, inb, _s, _sd) in edges if inb}),
        },
    }
