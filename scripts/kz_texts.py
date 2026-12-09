#!/usr/bin/env python3
"""Собирает все казахские тексты проекта в docs/kz-texts.md — для вычитки носителем языка.

Запуск из корня репозитория: python3 scripts/kz_texts.py
Тексты берутся прямо из кода, поэтому после правок достаточно перезапустить скрипт.
Раздел с замечаниями (NOTES) пишется руками здесь же.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ml"))
sys.path.insert(0, str(ROOT / "backend"))

NOTES = """\
## Как читать этот файл

Здесь собраны **все** казахские тексты, которые видит клиент: интерфейс приложения, причины риска,
описания схем, заготовленные ответы помощника и указания для модели. Слева — ключ или код, затем русский
текст и казахский. Файл собирается из кода командой `python3 scripts/kz_texts.py`; править нужно код
(пути указаны в заголовках разделов), а не этот файл.

**Озвучка демо (`/pitch/play/`) — только на русском**, казахской дорожки нет; с 10.12 у питча есть казахские
субтитры (кнопка «ҚАЗ»), а у экрана сцены — казахские подписи (клавиша L). Пульт и кабинет банка — на русском.
Голос помощника («Прослушать») на казахском читает синтезатор Piper — произношение тоже стоит послушать носителю.

**Новое с 10.12 — в конце файла, ещё не вычитано никем:** экран сцены, субтитры питча, раздатка для жюри и тексты
новых функций (что вам скажут дальше, Sabyr для получателя, «Меня обманули», сейф, SDK).

Тексты писал не носитель языка. Вычитка 09.12.2026 сделана по грамматике и единству терминов;
окончательное слово — за носителем.

## Что исправлено при вычитке 09.12.2026

| Где | Было | Стало | Почему |
|---|---|---|---|
| `error.no_trusted_contact` | Сенімді адам байланбаған. Оны «Сенімді адам» бөлімінде қосыңыз. | Сенімді тұлға қосылмаған. Оны «Сенімді тұлға» бөлімінде қосыңыз. | Везде в приложении раздел называется «Сенімді тұлға»; «байланбаған» — калька с «не привязан» |
| `stage.endedBody` | …рахмет! | …рақмет! | В остальных текстах — «рақмет» (норма орфографического словаря) |
| `demo.fillFriend` | Дос шоты | Достың шоты | Нужен родительный падеж |
| `sabyr.callText` | Банк ақша аударуды сұрап ешқашан қоңырау шалмайды: қауіпсіздік қызметі де, полиция да. Сөйлесу жүріп жатқанда… | Банк те, оның қауіпсіздік қызметі де, полиция да ақша аударуды сұрап ешқашан қоңырау шалмайды. Сөйлесіп тұрғанда… | Перечисление после двоеточия по-казахски читалось как обрыв фразы |

## Сомнительные места — прошу носителя языка посмотреть

1. **«Қауіп» или «тәуекел».** В интерфейсе риск назван «Қауіп деңгейі» (простое слово для пожилого клиента),
   а в указаниях модели — «Тәуекел деңгейі» (банковский термин). Клиент видит только первое. Оставить ли
   «қауіп», или банку привычнее «тәуекел»?
2. **«Сенімді тұлға».** Так в приложении названо доверенное лицо. В документах BCC может быть другой
   термин («сенімді адам», «сенім білдірілген тұлға»). Если у банка есть свой — заменить везде разом.
3. **«Тұтқаны қойыңыз»** («положите трубку») — понятно старшему поколению; для смартфона возможны
   «қоңырауды аяқтаңыз» или «сөйлесуді тоқтатыңыз». Мы оставили «тұтқаны қойыңыз» как более живое.
4. **«Банкаралық тізілім»** — межбанковский реестр. Возможен вариант «банкаралық реестр»: слово «тізілім»
   правильное, но в быту реже.
5. **«Алаяқтық» / «алаяқ»** — везде вместо «мошенничество / мошенник». Вариант «алаяқтық әрекет» не использовали.
6. **`sabyr.riskOf`: «100-ден»** — стоит под числом риска («87 / из 100»). Естественнее может быть
   «100 балдан» или «100-ден 87».
7. **`sabyr.headlineHigh`: «Сәл сабыр етейік»** — главный заголовок паузы, игра со словом «сабыр».
   Проверить, что звучит тепло, а не назидательно.
8. **`status.allowed`: «Растауды күтуде»** — статус в истории («ожидает подтверждения»). Возможно, лучше
   «Растау күтілуде».
9. **`sabyr.confirm`: «Бәрібір аудару»** («всё равно перевести») — не слишком ли разговорно для банка?
   Вариант: «Соған қарамастан аудару».
10. **`trusted.pendingChange`: «{name} тұлғасына ауыстыру {when} күшіне енеді»** — на место `{when}`
    подставляется дата и время («10 желтоқсан, 14:30»); проверить согласование.
11. **`relation.*`: «ұлы», «қызы», «жұбайы»…** — показываются рядом с именем («Данияр, ұлы»). Притяжательная
    форма третьего лица; на экране самого клиента, возможно, вернее «ұлыңыз», «қызыңыз».
12. **Причина `NIGHT`: «Аударым түнде жасалып жатыр»** и **`RUSH`: «Аударым қосымшаға кірген бойда, асығыс
    жасалып жатыр»** — проверить естественность оборота «жасалып жатыр».
13. **Причина `MANY_STRANGERS`: «…көптеген адамдар ақша аударады»** — после «көптеген» норма требует
    единственного числа («көптеген адам»); оставлено как есть до решения носителя.
14. **Обращение.** Клиенту везде «Сіз». Указания модели написаны на «сен» («Сен — Sabyr…») — это текст
    для модели, клиент его не видит; модель обязана отвечать на «сіз» (это записано в правилах).
15. **Ответы модели на казахском** формулируются на лету и здесь не перечислены. Причины риска, которые
    пишет модель, принимаются только если совпали числа и язык (иначе остаётся шаблон из таблицы ниже);
    грамматику модели никто не проверяет — стоит посмотреть 5–10 живых ответов глазами носителя.
16. **Причина правила «трубку положили»** (`backend/intervention/rules.py`, флаг `recent_call`):
    «Телефонмен сөйлескеннен кейін N минут өткенде аударым жасап жатырсыз, ал алушы сіз үшін жаңа».
    Проверить «N минут өткенде» и «сіз үшін жаңа» (в остальных текстах — «жаңа алушы»).
"""


def ts_pairs(path: Path) -> dict[str, str]:
    out = {}
    for m in re.finditer(r"^\s*'([\w.]+)':\s*'((?:[^'\\]|\\.)*)',?\s*$", path.read_text(encoding="utf-8"), re.M):
        out[m.group(1)] = m.group(2).replace("\\'", "'")
    return out


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", "<br>")


def table(rows, head=("Ключ", "Русский", "Казахский")) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(cell(c) for c in r) + " |" for r in rows]
    return "\n".join(lines) + "\n"


def js_pairs(path: Path) -> list[tuple[str, str]]:
    """Пары 'ключ': 'значение' из словаря в JS-файле (одинарные кавычки, по строке на пару или несколько в строке)."""
    text = path.read_text(encoding="utf-8")
    return [(a.replace("\\'", "'"), b.replace("\\'", "'"))
            for a, b in re.findall(r"'((?:[^'\\]|\\.)*)':\s*'((?:[^'\\]|\\.)*)'", text)]


def py_kz_strings(path: Path) -> list[tuple[str, str]]:
    """Соседние строки "ru": … / "kz": … из модуля Python (без импорта: модули функций тянут Django)."""
    text = path.read_text(encoding="utf-8")
    ru = re.findall(r'"ru":\s*f?"((?:[^"\\]|\\.)*)"', text)
    kz = re.findall(r'"kz":\s*f?"((?:[^"\\]|\\.)*)"', text)
    return list(zip(ru, kz)) if len(ru) == len(kz) else [("—", k) for k in kz]


def extra_sections() -> list[str]:
    out = []
    stage = js_pairs(ROOT / "mobile/public/stage/kz.js")
    out.append(f"## Экран сцены — `mobile/public/stage/kz.js` ({len(stage)} строк)\n")
    out.append("Подписи проектора; `{}` — место числа или названия.\n")
    out.append(table([(f"{n}", a, b) for n, (a, b) in enumerate(stage, 1)], ("№", "Русский", "Казахский")))

    html = (ROOT / "mobile/public/pitch/play/index.html").read_text(encoding="utf-8")
    ru_lines = {}
    for m in re.finditer(r'<section class="slide[^"]*" id="([^"]+)"(.*?)</section>', html, re.S):
        for q in re.finditer(r'<p data-s="(\d+)"[^>]*>(.*?)</p>', m.group(2), re.S):
            ru_lines[f"{m.group(1)}-{q.group(1)}"] = re.sub(r"<[^>]+>", "", q.group(2)).strip()
    caps = dict(js_pairs(ROOT / "mobile/public/pitch/play/captions-kz.js"))
    out.append(f"## Субтитры питча — `mobile/public/pitch/play/captions-kz.js` ({len(caps)} реплик)\n")
    out.append("Голос диктора русский, на экране — этот текст.\n")
    out.append(table([(f"`{k}`", ru_lines.get(k, "—"), v) for k, v in caps.items()], ("Слайд-шаг", "Русский", "Казахский")))
    missing = [k for k in ru_lines if k not in caps]
    if missing:
        out.append("Без перевода: " + ", ".join(f"`{k}`" for k in missing) + "\n")

    import ast
    src = (ROOT / "scripts/handout.py").read_text(encoding="utf-8")
    start = src.index("TEXT = {") + len("TEXT = ")
    end = src.index("\n}\n", start) + 2
    text = ast.literal_eval(src[start:end])
    rows = []
    for key, ru_v in text["ru"].items():
        kz_v = text["kz"][key]
        if isinstance(ru_v, str):
            rows.append((f"`{key}`", ru_v, kz_v))
        else:
            for n, (a, b) in enumerate(zip(ru_v, kz_v), 1):
                rows.append((f"`{key}` {n}", " — ".join(a) if isinstance(a, tuple) else a,
                             " — ".join(b) if isinstance(b, tuple) else b))
    out.append("## Раздатка для жюри — `scripts/handout.py`\n")
    out.append(table(rows))

    out.append("## Тексты новых функций (за флагами)\n")
    for rel, title in (("backend/features/next_steps.py", "«Что вам скажут дальше»"),
                       ("backend/features/recipient_guard.py", "Sabyr для получателя"),
                       ("backend/features/safe.py", "«Сейф»: причина паузы"),
                       ("backend/features/callcenter.py", "Ответ колл-центра")):
        pairs = py_kz_strings(ROOT / rel)
        if pairs:
            out.append(f"### {title} — `{rel}`\n")
            out.append(table([(str(n), a, b) for n, (a, b) in enumerate(pairs, 1)], ("№", "Русский", "Казахский")))
    return out


def main() -> None:
    from sabyr_ml import assistant_prompt as ap
    from sabyr_ml.reasons import REASONS
    from assistant import static_texts as st
    from intervention.schemes import SCHEMES

    out = ["# Казахские тексты Sabyr\n", NOTES]

    ru = ts_pairs(ROOT / "mobile/src/i18n/ru.ts")
    kz = ts_pairs(ROOT / "mobile/src/i18n/kz.ts")
    out.append(f"## Интерфейс приложения — `mobile/src/i18n/kz.ts` ({len(kz)} строк)\n")
    groups: dict[str, list] = {}
    for key, text in kz.items():
        groups.setdefault(key.split(".")[0], []).append((f"`{key}`", ru.get(key, "—"), text))
    for name, rows in groups.items():
        out.append(f"### {name}\n")
        out.append(table(rows))

    # Примерные значения признаков: шаблоны причин подставляют числа.
    sample = {"r_age_days": 3, "s_amount_ratio": 12, "s_amount_to_loan": 0.95, "s_recent_loan": 1}
    out.append("## Причины риска (шаблоны) — `ml/sabyr_ml/reasons.py`\n")
    out.append("Числа в примерах условные: «12 есе», «3 күн».\n")
    rows = []
    for code, (_f, _p, t_ru, t_kz) in REASONS.items():
        rows.append((f"`{code}`", t_ru(sample), t_kz(sample)))
        if code == "RECENT_LOAN":
            other = dict(sample, s_amount_to_loan=float("nan"))
            rows.append((f"`{code}` (сумма не близка к кредиту)", t_ru(other), t_kz(other)))
    out.append(table(rows, ("Код", "Русский", "Казахский")))

    out.append("## Схемы обмана — `backend/intervention/schemes.py`\n")
    rows = []
    for code, s in SCHEMES.items():
        rows.append((f"`{code}` — название", s["title"]["ru"], s["title"]["kz"]))
        rows.append((f"`{code}` — как действуют", s["how"]["ru"], s["how"]["kz"]))
    out.append(table(rows, ("Схема", "Русский", "Казахский")))

    out.append("## Заготовленные ответы помощника — `backend/assistant/static_texts.py`\n")
    out.append("Их клиент видит, когда модель не ответила за 5 секунд или недоступна.\n")
    rows = [(f"Первый вопрос, `{code}`", t["ru"], t["kz"]) for code, t in st.OPENING.items()]
    rows.append(("Совет", st.ADVICE["ru"], st.ADVICE["kz"]))
    rows.append(("Завершение", st.CLOSING["ru"], st.CLOSING["kz"]))
    out.append(table(rows, ("Реплика", "Русский", "Казахский")))

    out.append("## Указания для модели — `ml/sabyr_ml/assistant_prompt.py`\n")
    out.append("Клиент этого текста не видит, но от него зависит тон ответов на казахском.\n")
    rows = [(f"Схема `{code}`", t["ru"], t["kz"]) for code, t in ap.SCHEME_BRIEF.items()]
    rows.append(("Правила", ap._RULES["ru"], ap._RULES["kz"]))
    rows.append(("Сведения о переводе", ap._CONTEXT["ru"].strip(), ap._CONTEXT["kz"].strip()))
    rows.append(("Уровни", ", ".join(ap._LEVEL["ru"].values()), ", ".join(ap._LEVEL["kz"].values())))
    rows.append(("Пауза", ap._PAUSE["ru"].strip(), ap._PAUSE["kz"].strip()))
    rows.append(("Начало разговора", ap.START_MARKER["ru"], ap.START_MARKER["kz"]))
    out.append(table(rows, ("Часть", "Русский", "Казахский")))

    out += extra_sections()

    target = ROOT / "docs/kz-texts.md"
    target.write_text("\n".join(out), encoding="utf-8")
    print(f"{target.relative_to(ROOT)}: интерфейс {len(kz)}, причины {len(REASONS)}, схемы {len(SCHEMES)}")


if __name__ == "__main__":
    main()
