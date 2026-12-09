"""E4. «Меня обманули» (флаг report_scam): клиент понял, что уже состоявшийся перевод ушёл мошеннику.

Что происходит по нажатию в истории переводов:
1. счёт получателя помечается в журнале от имени банка отправителя (та же отметка, что после отказа
   доверенного лица) — следующий перевод на этот счёт остановится у любого банка-участника;
2. в журнал уходит запись «клиент сообщил о мошенничестве» по этому переводу;
3. клиент получает черновик заявления в полицию (PDF) с данными перевода.

Ничего никуда не отправляется: ни в полицию, ни в Антифрод-центр. Деньги приложение не возвращает и не обещает.
На стенде отметка ставится сразу; в банке сообщение сначала увидел бы аналитик (см. E9) — так отметку
нельзя поставить чужому счёту «в отместку», переведя на него один тенге.
"""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from django.core import signing
from django.db import transaction
from django.utils import timezone

from bank.models import Client, Transfer
from intervention.services import InterventionError

from .models import ScamReport

WINDOW_DAYS = 30            # сообщить можно о переводе не старше месяца
LINK_SECONDS = 15 * 60      # сколько живёт ссылка на черновик
_SALT = "sabyr.scam-statement"
_FONTS = Path(__file__).resolve().parent / "fonts"


def _own_transfer(client: Client, transfer_id, lock: bool = False) -> Transfer:
    qs = Transfer.objects.select_related("sender_account__owner", "sender_account__bank",
                                         "recipient_account__owner", "recipient_account__bank")
    if lock:
        qs = Transfer.objects.select_for_update(of=("self",)).select_related("sender_account", "recipient_account")
    transfer = qs.filter(id=transfer_id, sender_account__owner=client).first()
    if transfer is None:
        raise InterventionError("transfer_not_found", "Перевод не найден", status=404)
    return transfer


def _session(client: Client):
    """(когда клиент демо-сессии вошёл по QR, счёт мошенника его сессии); у обычного клиента — None."""
    from stage.models import DemoSession

    return DemoSession.objects.filter(client=client).values_list("created_at", "scam_account_id").first()


_UNSET = object()


def _refusal(client: Client, transfer: Transfer, session=_UNSET) -> tuple[str, str, int] | None:
    """Почему о переводе нельзя сообщить (код, текст, статус) — или None, если можно."""
    if transfer.status != Transfer.Status.CONFIRMED:
        return "not_confirmed", "Сообщить можно о переводе, который состоялся", 409
    if transfer.recipient_account.owner_id == client.id:
        return "own_account", "Это перевод на ваш собственный счёт", 400
    if (transfer.completed_at or transfer.created_at) < timezone.now() - timedelta(days=WINDOW_DAYS):
        return "too_old", f"Сообщить можно о переводе не старше {WINDOW_DAYS} дней", 400
    # Живое демо: история до входа по QR — заготовленная, её получатели общие для всех сессий зала.
    # Отметка такого счёта пережила бы сессию и остановила бы переводы других зрителей.
    session = _session(client) if session is _UNSET else session
    if session is not None:
        start, scam_account_id = session
        if transfer.created_at < start:
            return "seeded_history", "Это перевод из заготовленной истории демо — сообщить можно о своём переводе", 400
    return None


def _link(transfer: Transfer) -> str:
    return f"/api/statements/{signing.dumps(str(transfer.id), salt=_SALT)}"


def _view(report: ScamReport) -> dict:
    return {"transfer_id": str(report.transfer_id), "reported_at": report.created_at.isoformat(),
            "statement_url": _link(report.transfer),
            # False — только в живом демо: счёт общий для всех зрителей, отметку в реестр не ставим
            "account_marked": bool(report.transfer.features.get("_fraud_reported"))}


def _shared_demo_account(client: Client, transfer: Transfer) -> bool:
    """Живое демо: получатели из истории (и счёт Данияра) общие для всех сессий зала. Отметка такого счёта в
    реестре пережила бы сброс и изменила бы риск у других зрителей; свой счёт мошенника у сессии отдельный."""
    session = _session(client)
    return session is not None and transfer.recipient_account_id != session[1]


@transaction.atomic
def report(client: Client, transfer_id) -> dict:
    """Сообщить о своём состоявшемся переводе. Повторный вызов ничего не меняет и возвращает ту же запись."""
    transfer = _own_transfer(client, transfer_id, lock=True)
    existing = ScamReport.objects.filter(transfer=transfer).first()
    if existing:
        return _view(existing)
    refusal = _refusal(client, transfer)
    if refusal:
        raise InterventionError(refusal[0], refusal[1], status=refusal[2])

    # та же пара записей, что у «Сообщить о мошенничестве» после отмены: ответ клиента и отметка счёта
    from intervention import services as intervention

    from ledgerclient.models import WarningEvidence

    if _shared_demo_account(client, transfer):
        pass   # сообщение и черновик заявления — есть, отметки счёта нет (см. _shared_demo_account)
    elif WarningEvidence.objects.filter(transfer=transfer).exists():
        intervention._flag_as_reported(transfer)
    else:
        # предупреждения по этому переводу не было — отпечаток «показанного предупреждения» в реестр не пишем,
        # только отметку счёта
        intervention._flag_recipient(transfer)
        transfer.features = {**transfer.features, "_fraud_reported": True}
        transfer.save(update_fields=["features"])
    created = ScamReport.objects.create(transfer=transfer)

    from stage import services as stage_services   # пульт и кабинет банка на сцене обновятся сразу

    transaction.on_commit(lambda: stage_services.notify_client_change({client.id}))
    return _view(created)


def mine(client: Client) -> dict:
    """Отправленные сообщения и переводы, о которых ещё можно сообщить (для кнопки в истории)."""
    rows = ScamReport.objects.filter(transfer__sender_account__owner=client).select_related("transfer")
    session = _session(client)
    recent = (Transfer.objects.select_related("recipient_account")
              .filter(sender_account__owner=client, status=Transfer.Status.CONFIRMED, scam_report__isnull=True,
                      created_at__gte=timezone.now() - timedelta(days=WINDOW_DAYS + 1)).order_by("-created_at")[:100])
    return {"items": [_view(r) for r in rows.order_by("-created_at")],
            "available": [str(t.id) for t in recent if _refusal(client, t, session) is None]}


def transfer_from_link(token: str) -> Transfer:
    try:
        transfer_id = signing.loads(token, salt=_SALT, max_age=LINK_SECONDS)
    except signing.BadSignature:   # в том числе истёкший срок
        raise InterventionError("link_expired", "Ссылка устарела — откройте черновик из истории ещё раз", status=404)
    report_row = (ScamReport.objects.select_related(
        "transfer__sender_account__owner", "transfer__sender_account__bank",
        "transfer__recipient_account__owner", "transfer__recipient_account__bank")
        .filter(transfer_id=transfer_id).first())
    if report_row is None:
        raise InterventionError("transfer_not_found", "Перевод не найден", status=404)
    return report_row.transfer


# ----------------------------------------------------------------------------------------------- черновик заявления
TEXT = {
    "ru": {
        "draft": "ЧЕРНОВИК",
        "title": "Заявление о мошенничестве",
        "note": "Сформирован приложением Sabyr по данным вашего перевода. Никуда не отправлен: проверьте, "
                "допишите обстоятельства и подайте сами — в отделе полиции или по номеру 102.",
        "to": "В отдел полиции: ______________________________________________",
        "from": "От", "phone": "телефон",
        "ask": "Прошу провести проверку по факту мошенничества (статья 190 УК РК) и принять меры к розыску "
               "похищенных денег. Под влиянием обмана я перевёл(а) деньги на счёт, которым распоряжаются "
               "неизвестные мне лица.",
        "facts": "Данные перевода",
        "rows": ["Дата и время", "Сумма", "Счёт отправителя", "Счёт получателя", "Получатель (как показал банк)",
                 "Банк получателя", "Номер перевода в банке", "Оценка риска Sabyr в момент перевода",
                 "Сообщение в банк отправлено"],
        "risk": "{score} из 100", "norisk": "не рассчитывалась",
        "story": "Обстоятельства (заполните сами): кто и как с вами связался, кем представился, что просил сделать",
        "sign": "Дата: ____________        Подпись: ____________",
        "foot": "Счёт получателя отмечен в журнале банка. Sabyr не возвращает деньги и не подаёт заявление за вас.",
        "demo": "Демонстрационный стенд: все данные синтетические.",
    },
    "kz": {
        "draft": "ЖОБА",
        "title": "Алаяқтық туралы арыз",
        "note": "Sabyr қосымшасы аударымыңыздың деректері бойынша дайындады. Ешқайда жіберілген жоқ: тексеріп, "
                "мән-жайды толықтырып, өзіңіз тапсырыңыз — полиция бөлімінде немесе 102 нөмірі арқылы.",
        "to": "Полиция бөліміне: ______________________________________________",
        "from": "Кімнен", "phone": "телефон",
        "ask": "Алаяқтық фактісі бойынша (ҚР ҚК 190-бабы) тексеру жүргізуді және ұрланған ақшаны іздестіру "
               "шараларын қабылдауды сұраймын. Алдаудың ықпалымен мен ақшаны өзіме бейтаныс адамдар "
               "иелік ететін шотқа аудардым.",
        "facts": "Аударым деректері",
        "rows": ["Күні мен уақыты", "Сомасы", "Жіберушінің шоты", "Алушының шоты", "Алушы (банк көрсеткендей)",
                 "Алушының банкі", "Банктегі аударым нөмірі", "Аударым сәтіндегі Sabyr тәуекел бағасы",
                 "Банкке хабарлама жіберілді"],
        "risk": "100-ден {score}", "norisk": "есептелмеген",
        "story": "Мән-жай (өзіңіз толтырыңыз): сізбен кім, қалай байланысты, өзін кім деп таныстырды, не істеуді сұрады",
        "sign": "Күні: ____________        Қолы: ____________",
        "foot": "Алушының шоты банк журналында белгіленді. Sabyr ақшаны қайтармайды және сіздің орныңызға арыз бермейді.",
        "demo": "Демонстрациялық стенд: барлық деректер синтетикалық.",
    },
}


def _money(amount) -> str:
    return f"{int(amount):,}".replace(",", " ") + " ₸"


def statement_pdf(transfer: Transfer, lang: str = "ru") -> bytes:
    """Черновик заявления одной страницей A4. Шрифт Onest (OFL) — в нём есть казахские буквы и знак тенге."""
    from fpdf import FPDF   # библиотека нужна только этой функции

    tx = TEXT["kz" if lang == "kz" else "ru"]
    sender, recipient = transfer.sender_account, transfer.recipient_account
    reported = ScamReport.objects.get(transfer=transfer).created_at
    local = timezone.localtime
    values = [
        local(transfer.completed_at or transfer.created_at).strftime("%d.%m.%Y %H:%M"),
        _money(transfer.amount), sender.number, recipient.number, recipient.masked_name, recipient.bank.name,
        str(transfer.id),
        tx["risk"].format(score=transfer.risk_score) if transfer.risk_score is not None else tx["norisk"],
        local(reported).strftime("%d.%m.%Y %H:%M"),
    ]

    pdf = FPDF(format="A4", unit="mm")
    pdf.set_auto_page_break(False)
    pdf.add_font("Onest", "", str(_FONTS / "Onest_400Regular.ttf"))
    pdf.add_font("Onest", "B", str(_FONTS / "Onest_700Bold.ttf"))
    pdf.set_title(tx["title"])
    pdf.set_creator("Sabyr")
    pdf.add_page()
    pdf.set_margins(20, 18, 20)
    width = pdf.w - 40

    pdf.set_xy(20, 16)
    pdf.set_font("Onest", "B", 11)
    pdf.set_text_color(164, 70, 28)
    pdf.cell(width, 6, tx["draft"], new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(20, 24, 31)
    pdf.set_font("Onest", "B", 20)
    pdf.cell(width, 11, tx["title"], new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Onest", "", 9.5)
    pdf.set_text_color(90, 96, 106)
    pdf.multi_cell(width, 5, tx["note"], new_x="LMARGIN", new_y="NEXT")
    pdf.ln(5)

    pdf.set_text_color(20, 24, 31)
    pdf.set_font("Onest", "", 11)
    pdf.cell(width, 7, tx["to"], new_x="LMARGIN", new_y="NEXT")
    owner = sender.owner
    pdf.cell(width, 7, f"{tx['from']}: {owner.full_name}, {tx['phone']} {owner.phone}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.multi_cell(width, 6, tx["ask"], new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    pdf.set_font("Onest", "B", 12)
    pdf.cell(width, 8, tx["facts"], new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(210, 214, 220)
    for label, value in zip(tx["rows"], values):
        y = pdf.get_y()
        pdf.set_font("Onest", "", 9.5)
        pdf.set_text_color(90, 96, 106)
        pdf.cell(78, 8, label)
        pdf.set_font("Onest", "B", 10)
        pdf.set_text_color(20, 24, 31)
        pdf.cell(width - 78, 8, value, new_x="LMARGIN", new_y="NEXT")
        pdf.line(20, y + 8, 20 + width, y + 8)
    pdf.ln(6)

    pdf.set_font("Onest", "", 10.5)
    pdf.multi_cell(width, 6, tx["story"] + ":", new_x="LMARGIN", new_y="NEXT")
    for _ in range(5):
        pdf.ln(8)
        pdf.line(20, pdf.get_y(), 20 + width, pdf.get_y())
    pdf.ln(10)
    pdf.cell(width, 7, tx["sign"], new_x="LMARGIN", new_y="NEXT")

    pdf.set_xy(20, pdf.h - 28)
    pdf.set_font("Onest", "", 8.5)
    pdf.set_text_color(90, 96, 106)
    pdf.multi_cell(width, 4.5, tx["foot"] + "\n" + tx["demo"], new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
