#!/usr/bin/env python3
"""Сторож туннеля: следит, что телефоны зала могут открыть стенд, и сам чинит публичный адрес.

    python3 scripts/tunnel_watch.py            # работает, пока не остановят (Ctrl+C); make stage-up запускает его сам
    python3 scripts/tunnel_watch.py --once     # одна проверка, код возврата 0 — адрес отвечает

Раз в 10 секунд открывает публичный адрес стенда (`<адрес>/health`). Если он не отвечает 4 раза подряд (или контейнер
туннеля остановился), а сам стенд на этой машине жив, — перезапускает контейнер туннеля. У временного туннеля адрес при этом меняется:
сторож записывает новый адрес в сцену, и QR на экране перерисовывается сам. Телефонам, которые уже вошли по
старому QR, придётся отсканировать новый — поэтому туннель перезапускается только когда он действительно упал.

О каждом круге сторож отмечается на стенде (POST /api/stage/heartbeat) — это видно на странице готовности.
Нет интернета вообще — перезапуск не поможет: сторож пишет об этом и ждёт (см. план Б в docs/final-runbook.md).
"""
import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_public as sp  # noqa: E402 — общий код: чтение .env, адрес из журнала туннеля, вызовы API пульта

ROOT = sp.ROOT
PERIOD = 10          # секунд между проверками
FAILS_TO_RESTART = 4 # столько неудач подряд — туннель считается упавшим (40 секунд)
COOLDOWN = 120       # после перезапуска не трогаем туннель столько секунд: новый адрес появляется в DNS не сразу


def alive(url: str, timeout: float = 8) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/health", timeout=timeout) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def internet() -> bool:
    """Есть ли у ноутбука интернет вообще (без него перезапуск туннеля бессмыслен)."""
    for url in ("https://www.cloudflare.com/cdn-cgi/trace", "https://www.gstatic.com/generate_204"):
        try:
            with urllib.request.urlopen(url, timeout=6) as r:
                if r.status in (200, 204):
                    return True
        except (urllib.error.URLError, OSError):
            continue
    return False


def log(text: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


def container_running(service: str) -> bool:
    out = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", f"sabyr-{service}-1"],
                         capture_output=True, text=True).stdout.strip()
    return out == "true"


def restart_tunnel(service: str) -> None:
    # --no-deps: пересоздаётся только туннель. Без этого compose заодно пересоздавал backend, ws и web (посреди
    # показа — обрыв для всех телефонов), а со стендом из золотого тега ещё и подменял их образы текущими
    subprocess.run(sp.COMPOSE + ["--profile", service, "up", "-d", "--no-deps", "--force-recreate", service],
                   cwd=ROOT, capture_output=True, text=True)


def main() -> int:
    env = sp.read_env()
    port = env.get("HTTP_PORT") if env.get("SABYR_DOMAIN") else env.get("API_PORT", "8000")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--local", default=f"http://localhost:{port or 8000}")
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    local, key = args.local.rstrip("/"), env.get("STAGE_KEY", "")
    if not key:
        print("✗ Нет STAGE_KEY в .env")
        return 1
    named = bool(env.get("CLOUDFLARE_TUNNEL_TOKEN") and env.get("STAGE_PUBLIC_URL"))
    service = "tunnel-named" if named else "tunnel"

    fails, restarts, last_restart, said_offline = 0, 0, 0.0, False
    log(f"Сторож туннеля запущен ({'постоянный' if named else 'временный'} туннель), проверка раз в {PERIOD} с")
    while True:
        ok, url = False, ""
        try:
            stage = sp.api(local, key, "/stage/current")
            url = (stage.get("public_url") or "").rstrip("/")
        except (urllib.error.URLError, OSError, KeyError, ValueError):
            stage = None
        if stage is None:
            log("стенд на этой машине не отвечает — туннель не трогаю (make stage-up)")
        elif not url or "localhost" in url or "127.0.0.1" in url:
            log("публичного адреса нет (туннель не открыт) — жду")
        else:
            ok = alive(url)
            if ok:
                if fails:
                    log(f"адрес снова отвечает: {url}")
                fails, said_offline = 0, False
            else:
                fails += 1
                log(f"адрес не отвечает ({fails} из {FAILS_TO_RESTART}): {url}")
                # контейнер туннеля остановился — ждать четыре проверки незачем, поднимаем сразу
                dead = not container_running(service)
                if (fails >= FAILS_TO_RESTART or dead) and time.time() - last_restart > COOLDOWN:
                    if not internet():
                        # интернета нет — счёт неудач начинаем заново: после возвращения сети туннель
                        # обычно поднимается сам с тем же адресом, пересоздавать его (и менять QR) рано
                        fails = 0
                        if not said_offline:
                            log("! у ноутбука нет интернета — перезапуск не поможет. План Б: docs/final-runbook.md")
                            said_offline = True
                    else:
                        log("перезапускаю туннель…")
                        restart_tunnel(service)
                        restarts, last_restart, fails = restarts + 1, time.time(), 0
                        if not named:
                            try:
                                new = sp.quick_tunnel_url()
                                if new:
                                    sp.reachable(new)
                                    sp.api(local, key, f"/stage/{stage['code']}/settings", {"public_url": new})
                                    log(f"новый адрес записан в QR: {new}")
                                    url, ok = new, alive(new)
                                else:
                                    log("! новый адрес не получен — проверьте интернет и журнал контейнера tunnel")
                            except Exception as exc:   # сторож не должен умирать: попробует на следующем круге
                                log(f"! новый адрес не записан в QR ({type(exc).__name__}) — повторю")
                                last_restart = 0.0
        if stage is not None:
            try:
                sp.api(local, key, "/stage/heartbeat", {"name": "tunnel", "detail": {
                    "ok": ok, "url": url, "restarts": restarts, "fails": fails, "service": service}})
            except (urllib.error.URLError, OSError, ValueError):
                pass   # стенд без этой ручки (старый золотой тег) — сторож работает и без отметки
        if args.once:
            return 0 if ok else 2
        time.sleep(PERIOD)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        log("Сторож остановлен")
