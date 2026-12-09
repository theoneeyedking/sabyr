#!/usr/bin/env python3
"""D4. Раздатка для жюри: одна страница A4, PDF на русском и казахском.

    make handout            # в Docker, ничего ставить не нужно → docs/handout/sabyr-handout-ru.pdf и -kz.pdf
    HANDOUT_CONTACTS="Имя Фамилия · +7 … · почта" make handout     # контакты команды в подвале

Цифры и отличия — только из docs/competitors.md (раздел «Проверка фактов для слайдов»). Казахский текст
ждёт проверки носителем языка (docs/kz-texts.md).
"""
import io
import os
import sys
from pathlib import Path

import qrcode
from fpdf import FPDF

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "backend" / "features" / "fonts"
OUT = ROOT / "docs" / "handout"
PITCH = os.environ.get("HANDOUT_PITCH_URL", "https://sabyr-three.vercel.app/pitch/")
REPO = os.environ.get("HANDOUT_REPO_URL", "https://github.com/theoneeyedking/sabyr")
CONTACTS = os.environ.get("HANDOUT_CONTACTS", "")

NAVY, INK, MUTED, ACCENT, LINE = (20, 54, 92), (20, 24, 31), (90, 96, 106), (164, 70, 28), (210, 214, 220)

TEXT = {
    "ru": {
        "tag": "Хакатон Bank CenterCredit · финал, Тараз, 11 декабря 2026",
        "title": "Sabyr — пауза перед переводом мошеннику",
        "lead": "Защита клиента банка от социальной инженерии: приложение останавливает рискованный перевод, "
                "объясняет причины и подключает близкого человека.",
        "h_problem": "Проблема",
        "problem": [
            "Мошенник не взламывает банк — он убеждает человека перевести деньги самому.",
            "«Положите трубку и переведите на безопасный счёт»: в момент перевода звонка уже нет, "
            "и блокировка «при звонке» не срабатывает.",
            "761 иск о возврате денег после мошенничества поступил в суды Жамбылской области за первое полугодие 2026 года "
            "(Казинформ, 31.07.2026, по отчёту областного суда).",
        ],
        "h_does": "Что делает Sabyr",
        "does": [
            ("Оценивает перевод с двух сторон", "две модели: поведение отправителя и счёт получателя"),
            ("Ставит паузу и объясняет", "три причины риска простыми словами, на казахском и русском"),
            ("Задаёт вопрос", "ИИ-помощник спрашивает, кто попросил перевести и зачем"),
            ("Зовёт доверенное лицо", "близкий человек видит причины и может отклонить перевод"),
            ("Предупреждает другие банки", "счёт мошенника получает отметку в общем реестре"),
        ],
        "h_diff": "Три отличия",
        "diff": [
            ("Объясняет, а не только останавливает.", "Клиент видит причины и схему обмана, а не молчаливый отказ."),
            ("Видит схемы без звонка.", "Фейковый магазин, «курьер», перевод после того, как трубку положили: "
                                        "риск считается и по счёту получателя."),
            ("Оставляет доказательство.", "В реестре — отпечаток показанного предупреждения и ответов клиента "
                                         "со временем: это защищает и клиента, и банк в споре."),
        ],
        "h_honest": "Честно",
        "honest": "Данные стенда синтетические. Обмен отметками между банками — предложение, а не действующая система. "
                  "Просим тестовый контур, обезличенную выборку и восемь недель пилота в теневом режиме.",
        "qr_pitch": "Страница проекта и демо", "qr_repo": "Код на GitHub",
        "team": "Команда Sabyr", "contacts": "Контакты",
    },
    "kz": {
        "tag": "Bank CenterCredit хакатоны · финал, Тараз, 2026 жылғы 11 желтоқсан",
        "title": "Sabyr — алаяққа аударым алдындағы үзіліс",
        "lead": "Банк клиентін әлеуметтік инженериядан қорғау: қосымша күмәнді аударымды тоқтатады, "
                "себебін түсіндіреді және жақын адамды қосады.",
        "h_problem": "Мәселе",
        "problem": [
            "Алаяқ банкті бұзбайды — ол адамды ақшаны өзі аударуға көндіреді.",
            "«Тұтқаны қойыңыз да, қауіпсіз шотқа аударыңыз»: аударым сәтінде қоңырау жоқ, "
            "сондықтан «қоңырау кезіндегі» бұғаттау іске қосылмайды.",
            "2026 жылдың бірінші жартыжылдығында Жамбыл облысының соттарына алаяқтықтан кейін ақшаны қайтару туралы "
            "761 талап арыз түсті (ҚазАқпарат, 31.07.2026, облыстық сот есебі бойынша).",
        ],
        "h_does": "Sabyr не істейді",
        "does": [
            ("Аударымды екі жақтан бағалайды", "екі модель: жіберушінің әрекеті және алушының шоты"),
            ("Үзіліс жасап, түсіндіреді", "тәуекелдің үш себебі қарапайым тілмен, қазақша және орысша"),
            ("Сұрақ қояды", "ЖИ-көмекші кім және не үшін аударуды сұрағанын нақтылайды"),
            ("Сенімді тұлғаны шақырады", "жақын адам себептерді көріп, аударымнан бас тарта алады"),
            ("Басқа банктерді ескертеді", "алаяқтың шоты ортақ тізілімде белгіленеді"),
        ],
        "h_diff": "Үш айырмашылық",
        "diff": [
            ("Тоқтатып қана қоймай, түсіндіреді.", "Клиент үнсіз бас тартуды емес, себептер мен алдау схемасын көреді."),
            ("Қоңыраусыз схемаларды көреді.", "Жалған дүкен, «курьер», тұтқа қойылғаннан кейінгі аударым: "
                                             "тәуекел алушының шоты бойынша да есептеледі."),
            ("Дәлел қалдырады.", "Тізілімде көрсетілген ескертудің және клиент жауаптарының уақыты бар ізі сақталады: "
                                 "бұл дау кезінде клиентті де, банкті де қорғайды."),
        ],
        "h_honest": "Ашығын айтсақ",
        "honest": "Стенд деректері синтетикалық. Банктер арасында белгі алмасу — қолданыстағы жүйе емес, ұсыныс. "
                  "Тест контурын, иесіздендірілген іріктемені және көлеңкелі режимде сегіз апталық пилотты сұраймыз.",
        "qr_pitch": "Жоба беті және демо", "qr_repo": "GitHub-тағы код",
        "team": "Sabyr командасы", "contacts": "Байланыс",
    },
}


def qr_png(url: str) -> io.BytesIO:
    # в RGB: однобитный PNG библиотека PDF рисует полосами
    img = qrcode.make(url, box_size=8, border=1, error_correction=qrcode.constants.ERROR_CORRECT_M).get_image().convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def build(lang: str) -> Path:
    t = TEXT[lang]
    pdf = FPDF(format="A4", unit="mm")
    pdf.set_auto_page_break(False)
    pdf.add_font("Onest", "", str(FONTS / "Onest_400Regular.ttf"))
    pdf.add_font("Onest", "B", str(FONTS / "Onest_700Bold.ttf"))
    pdf.add_page()
    left, width = 16, 178
    pdf.set_margins(left, 14, 16)

    # шапка
    pdf.set_fill_color(*NAVY)
    pdf.rect(0, 0, 210, 44, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(left, 9)
    pdf.set_font("Onest", "", 9)
    pdf.cell(width, 5, t["tag"])
    pdf.set_xy(left, 16)
    pdf.set_font("Onest", "B", 21)
    pdf.cell(width, 10, t["title"])
    pdf.set_xy(left, 28)
    pdf.set_font("Onest", "", 10.5)
    pdf.multi_cell(width, 5.2, t["lead"])

    y = 50

    def heading(text: str, y: float) -> float:
        pdf.set_xy(left, y)
        pdf.set_text_color(*ACCENT)
        pdf.set_font("Onest", "B", 12.5)
        pdf.cell(width, 6, text.upper())
        return y + 8

    def para(text: str, y: float, w: float = width, x: float = left, size: float = 10.5, bold: bool = False) -> float:
        pdf.set_xy(x, y)
        pdf.set_text_color(*INK)
        pdf.set_font("Onest", "B" if bold else "", size)
        pdf.multi_cell(w, size * 0.48, text)
        return pdf.get_y()

    y = heading(t["h_problem"], y)
    for line in t["problem"]:
        pdf.set_fill_color(*ACCENT)
        pdf.rect(left, y + 1.8, 1.6, 1.6, "F")
        y = para(line, y, w=width - 5, x=left + 5) + 1.6
    y += 3

    y = heading(t["h_does"], y)
    for i, (head, tail) in enumerate(t["does"], 1):
        pdf.set_fill_color(*NAVY)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Onest", "B", 9.5)
        pdf.set_xy(left, y + 0.2)
        pdf.cell(5.4, 5.4, str(i), align="C", fill=True)
        pdf.set_xy(left + 8, y)
        pdf.set_text_color(*INK)
        pdf.set_font("Onest", "B", 10.5)
        pdf.write(5.4, head + " — ")
        pdf.set_font("Onest", "", 10.5)
        pdf.set_text_color(*MUTED)
        pdf.write(5.4, tail)
        y = pdf.get_y() + 7.4
    y += 2

    y = heading(t["h_diff"], y)
    for head, tail in t["diff"]:
        pdf.set_xy(left, y)
        pdf.set_text_color(*INK)
        pdf.set_font("Onest", "B", 10.5)
        pdf.write(5.2, head + " ")
        pdf.set_font("Onest", "", 10.5)
        pdf.write(5.2, tail)
        y = pdf.get_y() + 7.6
    y += 2

    y = heading(t["h_honest"], y)
    y = para(t["honest"], y) + 5

    # подвал: два QR и контакты
    foot = max(y, 232)
    pdf.set_draw_color(*LINE)
    pdf.line(left, foot, left + width, foot)
    size = 34
    for i, (url, label) in enumerate(((PITCH, t["qr_pitch"]), (REPO, t["qr_repo"]))):
        x = left + i * 62
        pdf.image(qr_png(url), x=x, y=foot + 5, w=size, h=size)
        pdf.set_xy(x, foot + 6 + size)
        pdf.set_text_color(*INK)
        pdf.set_font("Onest", "B", 9.5)
        pdf.cell(56, 4.6, label)
        pdf.set_xy(x, foot + 11 + size)
        pdf.set_text_color(*MUTED)
        pdf.set_font("Onest", "", 7.6)
        pdf.cell(56, 4, url.replace("https://", ""))
    x = left + 126
    pdf.set_xy(x, foot + 6)
    pdf.set_text_color(*NAVY)
    pdf.set_font("Onest", "B", 13)
    pdf.cell(52, 6, t["team"])
    pdf.set_xy(x, foot + 14)
    pdf.set_text_color(*MUTED)
    pdf.set_font("Onest", "", 9)
    pdf.cell(52, 4.6, t["contacts"] + ":")
    pdf.set_xy(x, foot + 19.5)
    pdf.set_text_color(*INK)
    pdf.set_font("Onest", "", 9.5)
    if CONTACTS:
        pdf.multi_cell(52, 4.8, CONTACTS.replace(" · ", "\n"))
    else:   # контактов нет — оставляем строки, чтобы вписать от руки
        for k in range(3):
            pdf.line(x, foot + 25 + k * 7, x + 50, foot + 25 + k * 7)
    if pdf.page_no() != 1 or foot + 50 > 297:
        raise SystemExit(f"✗ {lang}: текст не помещается на одну страницу (подвал на {foot:.0f} мм)")
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"sabyr-handout-{lang}.pdf"
    pdf.output(str(path))
    return path


if __name__ == "__main__":
    for lang in ("ru", "kz"):
        print("✓", build(lang).relative_to(ROOT))
    sys.exit(0)
