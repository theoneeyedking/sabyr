#!/usr/bin/env python3
"""Сцены показа из docs/speech.md → подсказки для окна ведущего и проверка темпа речи.

    python3 scripts/show_scenes.py            # собрать mobile/public/stage/show-speech.json и показать таблицу слов
    python3 scripts/show_scenes.py --check    # только проверить: код 1, если сцена не укладывается в 130 слов/мин

Источник — раздел «Показ на 5 минут»: заголовок `### Сцена N · 0:00–0:40 · название`, реплики — строки с `>`,
`Действие:` и `Откат:` — подсказки ведущему. Экран режиссёра читает готовый JSON; после правки речи скрипт
нужно запустить заново (тест backend сверяет, что JSON не отстал).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEECH = ROOT / "docs" / "speech.md"
OUT = ROOT / "mobile" / "public" / "stage" / "show-speech.json"
WPM_MAX = 130          # быстрее читать нельзя — жюри не успеет услышать
HEAD = re.compile(r"^### Сцена (\d+) · (\d+):(\d\d)[–-](\d+):(\d\d) · (.+)$")
WORD = re.compile(r"[0-9A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]+")


def parse(text: str) -> list[dict]:
    scenes: list[dict] = []
    cur = None
    for line in text.splitlines():
        m = HEAD.match(line.strip())
        if m:
            n, m1, s1, m2, s2, title = m.groups()
            cur = {"n": int(n), "title": title.strip(), "start": int(m1) * 60 + int(s1), "end": int(m2) * 60 + int(s2),
                   "say": [], "action": "", "fallback": ""}
            scenes.append(cur)
        elif cur is not None and line.startswith("## "):
            cur = None                                   # раздел показа закончился
        elif cur is not None and line.startswith(">"):
            cur["say"].append(line.lstrip("> ").strip())
        elif cur is not None and line.startswith("Действие:"):
            cur["action"] = line.split(":", 1)[1].strip()
        elif cur is not None and line.startswith("Откат:"):
            cur["fallback"] = line.split(":", 1)[1].strip()
    for s in scenes:
        s["seconds"] = s["end"] - s["start"]
        s["words"] = len(WORD.findall(" ".join(s["say"])))
        s["wpm"] = round(s["words"] * 60 / s["seconds"]) if s["seconds"] else 0
    return scenes


def build() -> dict:
    scenes = parse(SPEECH.read_text(encoding="utf-8"))
    return {"total": scenes[-1]["end"] if scenes else 0, "limit": 300, "scenes": scenes}


def main() -> int:
    data = build()
    bad = [s for s in data["scenes"] if s["wpm"] > WPM_MAX]
    gaps = [b["n"] for a, b in zip(data["scenes"], data["scenes"][1:]) if a["end"] != b["start"]]
    print(f"{'№':>2}  {'время':11}  {'сек':>3}  {'слов':>4}  {'сл/мин':>6}  сцена")
    for s in data["scenes"]:
        t = f"{s['start'] // 60}:{s['start'] % 60:02d}–{s['end'] // 60}:{s['end'] % 60:02d}"
        print(f"{s['n']:>2}  {t:11}  {s['seconds']:>3}  {s['words']:>4}  {s['wpm']:>6}  {s['title']}{'   ← сократить' if s in bad else ''}")
    words = sum(s["words"] for s in data["scenes"])
    print(f"Всего: {words} слов на {data['total']} с ({round(words * 60 / data['total'])} сл/мин в среднем), запас до 5:00 — {300 - data['total']} с")
    if gaps:
        print(f"Сцены идут не встык: {gaps}")
    if "--check" not in sys.argv:
        OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"Записано: {OUT.relative_to(ROOT)}")
    return 1 if bad or gaps or len(data["scenes"]) != 12 else 0


if __name__ == "__main__":
    sys.exit(main())
