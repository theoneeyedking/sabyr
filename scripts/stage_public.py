#!/usr/bin/env python3
"""Публичный адрес стенда: узнаёт адрес туннеля, проверяет его и сообщает стенду — QR на сцене строится из него.

    python3 scripts/stage_public.py            # после запуска туннеля (это делает make tunnel / make stage-up)
    python3 scripts/stage_public.py --clear    # туннель закрыт: QR снова строится из STAGE_PUBLIC_URL или адреса страницы
    python3 scripts/stage_public.py --url https://demo.example.kz   # свой адрес (постоянный туннель, сервер)

Временный туннель (Cloudflare Quick Tunnel) получает новый случайный адрес при каждом запуске, поэтому адрес
не хранится в .env: скрипт читает его из журнала контейнера tunnel и записывает в сцену через API пульта
(POST /api/stage/<код>/settings). Экран сцены и пульт перерисовывают QR сразу, без перезагрузки.
Если в .env заданы CLOUDFLARE_TUNNEL_TOKEN и STAGE_PUBLIC_URL — работает постоянный туннель, адрес берётся оттуда.
"""
import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.prod.yml"]


def read_env() -> dict:
    env = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def api(base: str, key: str, path: str, body: dict | None = None):
    req = urllib.request.Request(f"{base}/api{path}", method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-Stage-Key": key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def tunnel_started_at() -> str:
    """Время последнего запуска контейнера tunnel (для отбора строк журнала); пусто, если контейнера нет."""
    cid = subprocess.run(COMPOSE + ["--profile", "tunnel", "ps", "-q", "tunnel"], capture_output=True, text=True,
                         cwd=ROOT).stdout.strip().splitlines()
    if not cid:
        return ""
    return subprocess.run(["docker", "inspect", "-f", "{{.State.StartedAt}}", cid[0]], capture_output=True,
                          text=True).stdout.strip()


def quick_tunnel_url(wait: int = 60) -> str:
    """Адрес из журнала контейнера tunnel — только из строк после его последнего запуска.

    Остановленный и снова запущенный контейнер (перезагрузка ноутбука) получает новый адрес, а в журнале
    остаётся прежний: без отбора по времени в QR попадал устаревший адрес (ошибка 530), пока не напечатан новый.
    """
    for _ in range(wait):
        since = tunnel_started_at()
        cmd = COMPOSE + ["--profile", "tunnel", "logs", "--no-log-prefix"] + (["--since", since] if since else []) + ["tunnel"]
        logs = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
        found = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", logs.stdout + logs.stderr)
        if found:
            return found[-1]
        time.sleep(1)
    return ""


def reachable(url: str, wait: int = 90) -> bool:
    """Новый адрес появляется в DNS не сразу — ждём, пока стенд ответит через него."""
    for _ in range(wait // 3):
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=8) as r:
                if r.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(3)
    return False


def main() -> int:
    env = read_env()
    port = env.get("HTTP_PORT") if env.get("SABYR_DOMAIN") else env.get("API_PORT", "8000")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--local", default=f"http://localhost:{port or 8000}", help="адрес стенда на этой машине")
    ap.add_argument("--key", default=env.get("STAGE_KEY", ""))
    ap.add_argument("--url", default="", help="публичный адрес; по умолчанию — из журнала туннеля")
    ap.add_argument("--clear", action="store_true", help="забыть публичный адрес")
    args = ap.parse_args()
    local = args.local.rstrip("/")
    if not args.key:
        print("✗ Нет ключа ведущего: задайте STAGE_KEY в .env")
        return 1
    try:
        code = api(local, args.key, "/stage/current")["code"]
    except (urllib.error.URLError, OSError) as e:
        print(f"✗ Стенд {local} не отвечает: {e}. Сначала: make stage-up")
        return 1
    if args.clear:
        api(local, args.key, f"/stage/{code}/settings", {"public_url": ""})
        print("Публичный адрес снят: QR снова строится из STAGE_PUBLIC_URL или адреса страницы.")
        return 0

    named = bool(env.get("CLOUDFLARE_TUNNEL_TOKEN") and env.get("STAGE_PUBLIC_URL"))
    url = (args.url or (env["STAGE_PUBLIC_URL"] if named else "")).rstrip("/")
    if not url:
        print("Жду адрес туннеля…")
        url = quick_tunnel_url()
    if not url:
        print("✗ Адрес туннеля не получен. Журнал: docker compose -f docker-compose.yml -f docker-compose.prod.yml "
              "--profile tunnel logs tunnel")
        return 1
    print(f"Адрес: {url} — проверяю, что стенд через него отвечает…")
    ok = reachable(url)
    api(local, args.key, f"/stage/{code}/settings", {"public_url": url})
    print()
    if not ok:
        print("! Через этот адрес стенд пока не ответил (DNS этой машины или сеть). Адрес в QR записан;")
        print(f"  проверьте с телефона: {url}/health — и повторите make preflight.")
    print(f"Адрес для телефонов: {url}")
    print(f"  QR на экране сцены ведёт на:  {url}/demo/{code}")
    print(f"  экран сцены (на проектор):    {local}/stage/        или {url}/stage/")
    print(f"  пульт (на ноутбуке):          {local}/stage/control.html")
    print(f"  кабинет банка:                {local}/stage/bank.html")
    print(f"  пульт с телефона ведущего:    {url}/stage/control.html   (ключ ведущего — STAGE_KEY из .env)")
    print(f"  страница проекта и демо:      {url}/pitch/")
    print("Стенд сейчас открыт в интернет. Закрыть: make tunnel-stop")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
