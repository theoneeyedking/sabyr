#!/usr/bin/env python3
"""Последняя проверка перед выходом на сцену: всё, что не видно со страницы готовности.

    make final-check          (или python3 scripts/final_check.py)

Сначала — обычная проверка готовности стенда (scripts/preflight.py: backend, реестр, LLM, сцена, WebSocket,
сторож туннеля). Затем — то, что вокруг стенда: какая версия запущена (золотой тег), отвечает ли публичный
адрес из QR, какие флаги включены, питание и сон ноутбука, место на диске, запасная запись и APK.
К LLM не обращается. Код возврата: 0 — можно выходить, 1 — есть «✗».
"""
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_public as sp  # noqa: E402

ROOT = sp.ROOT
MARK = {"ok": "✓", "warn": "!", "fail": "✗"}
rows: list[tuple[str, str, str]] = []


def add(status: str, title: str, detail: str) -> None:
    rows.append((status, title, detail))
    print(f"  {MARK[status]} {title}: {detail}")


def sh(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def version() -> None:
    tag = sh("git", "tag", "-l", "golden-*", "--sort=-v:refname").splitlines()
    tag = tag[0] if tag else ""
    image = sh("docker", "inspect", "-f", "{{.Config.Image}}", "sabyr-backend-1")
    if not image:
        add("fail", "Версия стенда", "backend не запущен — make stage-up-golden")
    elif tag and image.endswith(f":{tag}"):
        add("ok", "Версия стенда", f"золотой тег {tag} (образ {image})")
    else:
        add("warn", "Версия стенда", f"запущен образ {image}, а последний золотой тег — {tag or 'нет'}. "
                                     f"На сцену — make stage-up-golden")


def public(local: str, key: str) -> None:
    try:
        stage = sp.api(local, key, "/stage/current")
    except (urllib.error.URLError, OSError, ValueError):
        add("fail", "Адрес в QR", "стенд не отвечает")
        return
    url = (stage.get("public_url") or "").rstrip("/")
    if not url:
        add("warn", "Адрес в QR", "публичного адреса нет — QR ведёт на этот ноутбук. make stage-up (или план Б: make stage-lan)")
        return
    t0 = time.time()
    try:
        with urllib.request.urlopen(f"{url}/health", timeout=10) as r:
            ok = r.status == 200
    except (urllib.error.URLError, OSError):
        ok = False
    ms = int((time.time() - t0) * 1000)
    add("ok" if ok and ms < 3000 else "warn" if ok else "fail", "Адрес в QR",
        f"{url} — {'отвечает за ' + str(ms) + ' мс' if ok else 'НЕ отвечает: make stage-up'}")
    try:
        on = [f["title"] for f in sp.api(local, key, "/stage/flags").get("flags", []) if f.get("enabled")]
        add("ok", "Включённые флаги", ", ".join(on) if on else "нет — идёт основной сценарий")
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        pass


def laptop() -> None:
    supplies = list(Path("/sys/class/power_supply").glob("*/online"))
    online = any(p.read_text().strip() == "1" for p in supplies if p.exists())
    cap = next((p.read_text().strip() for p in Path("/sys/class/power_supply").glob("BAT*/capacity")), None)
    if supplies:
        add("ok" if online else "warn", "Питание", ("от сети" if online else "ОТ БАТАРЕИ — подключите зарядку")
            + (f", заряд {cap}%" if cap else ""))
    inhibit = sh("systemd-inhibit", "--list", "--no-pager")
    held = any(w in line for line in inhibit.splitlines() for w in ("sleep", "idle", "handle-lid-switch"))
    add("ok" if held else "warn", "Сон ноутбука",
        "заблокирован" if held else "не заблокирован — ноутбук может уснуть посреди показа (см. docs/final-runbook.md)")
    free = shutil.disk_usage(ROOT).free / 2**30
    add("ok" if free > 5 else "warn" if free > 1 else "fail", "Место на диске", f"свободно {free:.0f} ГБ")


def files() -> None:
    for title, rel, hint in (
        ("Запасная запись показа", "docs/backup/sabyr-demo.mp4", "node mobile/e2e/record_backup.js"),
        ("APK для телефона команды", "mobile/dist-android/sabyr.apk", "make apk API=…"),
    ):
        p = ROOT / rel
        if p.exists() and p.stat().st_size > 100_000:
            age = (time.time() - p.stat().st_mtime) / 86400
            add("ok", title, f"{rel}, {p.stat().st_size / 2**20:.0f} МБ, {age:.0f} дн. назад")
        else:
            add("warn", title, f"нет файла {rel} ({hint})")


def main() -> int:
    env = sp.read_env()
    port = env.get("HTTP_PORT") if env.get("SABYR_DOMAIN") else env.get("API_PORT", "8000")
    local, key = f"http://localhost:{port or 8000}", env.get("STAGE_KEY", "")
    print("1. Стенд", flush=True)
    pre = subprocess.run([sys.executable, str(ROOT / "scripts" / "preflight.py")], cwd=ROOT).returncode
    print("\n2. Вокруг стенда", flush=True)
    version()
    public(local, key)
    laptop()
    files()
    bad = [r for r in rows if r[0] == "fail"]
    warn = [r for r in rows if r[0] == "warn"]
    print()
    if pre or bad:
        print("✗ Выходить нельзя: исправьте строки с «✗» выше.")
        return 1
    print("✓ Можно выходить на сцену." + (f" Оговорок: {len(warn)} — прочитайте строки с «!»." if warn else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
