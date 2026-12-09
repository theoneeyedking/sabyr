#!/usr/bin/env python3
"""Журнал репетиций: времена сцен из режиссёра показа → docs/rehearsal-log.md.

    make rehearsal-log        (или python3 scripts/rehearsal_log.py)

Режиссёр (/stage/director.html) в конце показа сохраняет на стенде, сколько шла каждая сцена. Скрипт забирает
эти отметки и дописывает в журнал те, которых там ещё нет. Числа — только измеренные, ничего не придумывается.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_public as sp  # noqa: E402

LOG = sp.ROOT / "docs" / "rehearsal-log.md"
HEAD = """# Журнал репетиций

Времена сцен, измеренные режиссёром показа (`/stage/director.html`). Дописывает `make rehearsal-log`.
План по сценам — `docs/speech.md`. «Факт» больше плана более чем на 3 с помечен **жирным**.
"""


def clock(sec: float) -> str:
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def main() -> int:
    env = sp.read_env()
    port = env.get("HTTP_PORT") if env.get("SABYR_DOMAIN") else env.get("API_PORT", "8000")
    key = env.get("STAGE_KEY", "")
    if not key:
        print("✗ Нет STAGE_KEY в .env")
        return 1
    try:
        rows = sp.api(f"http://localhost:{port or 8000}", key, "/stage/heartbeat?prefix=rehearsal-")["rows"]
    except Exception as exc:   # noqa: BLE001
        print(f"✗ Стенд не отвечает ({type(exc).__name__}) — make stage-up")
        return 1
    text = LOG.read_text() if LOG.exists() else HEAD
    added = 0
    for row in rows:
        mark = f"<!-- {row['name']} -->"
        d = row.get("detail") or {}
        if mark in text or not d.get("scenes"):
            continue
        over = d.get("total", 0) - d.get("limit", 300)
        note = d.get("note") or ""
        text += f"\n{mark}\n## {d.get('at', row['at'])[:16].replace('T', ' ')} UTC — {d.get('mode', 'показ')}" \
                f"{' · ' + note if note else ''}\n\n" \
                f"Всего: **{clock(d.get('total', 0))}** из {clock(d.get('limit', 300))}" \
                f"{' — перебор ' + str(int(round(over))) + ' с' if over > 0 else ''}\n\n" \
                "| № | Сцена | План, с | Факт, с | Начало (план) |\n|---|---|---|---|---|\n"
        for s in d["scenes"]:
            fact = f"**{s['actual']}**" if s["actual"] > s["planned"] + 3 else str(s["actual"])
            text += f"| {s['n']} | {s['title']} | {s['planned']} | {fact} | {clock(s['start'])} ({clock(s['plan_start'])}) |\n"
        added += 1
    LOG.write_text(text)
    print(f"✓ В журнал дописано показов: {added} (всего на стенде {len(rows)}) — {LOG.relative_to(sp.ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
