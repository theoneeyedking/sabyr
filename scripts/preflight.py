#!/usr/bin/env python3
"""Готовность стенда к показу: то же, что страница /stage/health.html, но из терминала.

    python scripts/preflight.py [--url http://localhost:18080] [--key <STAGE_KEY>] [--llm]

Адрес и ключ по умолчанию берутся из .env (HTTP_PORT или API_PORT, STAGE_KEY). К LLM скрипт не обращается;
--llm делает один настоящий короткий запрос (расходует лимит ключа). Код возврата: 0 — можно показывать
(возможно, с оговорками), 1 — показывать нельзя.
"""
import argparse
import base64
import json
import os
import socket
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

MARK = {"ok": "✓", "warn": "!", "fail": "✗"}


def read_env() -> dict:
    env = {}
    path = Path(__file__).resolve().parent.parent / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def lan_addresses() -> list[str]:
    """Адреса этой машины в локальной сети — по ним стенд открывают телефоны в общем Wi-Fi."""
    found = set()
    for target in ("10.255.255.255", "192.168.255.255", "172.31.255.255"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((target, 1))   # пакеты не отправляются: только выбор интерфейса
            found.add(s.getsockname()[0])
            s.close()
        except OSError:
            pass
    return sorted(a for a in found if not a.startswith("127."))


def call(url: str, key: str, method: str = "GET", timeout: float = 30):
    req = urllib.request.Request(url, method=method, headers={"X-Stage-Key": key, "Accept": "application/json"},
                                 data=b"" if method == "POST" else None)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def websocket_check(base: str, code: str, key: str) -> dict:
    """Рукопожатие WebSocket и первое сообщение с ключом — без сторонних библиотек."""
    title = "WebSocket (мгновенные события)"
    u = urlparse(base)
    port = u.port or (443 if u.scheme == "https" else 80)
    try:
        sock = socket.create_connection((u.hostname, port), timeout=5)
        if u.scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=u.hostname)
        nonce = base64.b64encode(os.urandom(16)).decode()
        sock.sendall((f"GET /ws/stage/{code} HTTP/1.1\r\nHost: {u.netloc}\r\nUpgrade: websocket\r\n"
                      f"Connection: Upgrade\r\nSec-WebSocket-Key: {nonce}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = sock.recv(4096).decode("latin-1")
        if " 101 " not in head.split("\r\n", 1)[0]:
            return {"title": title, "status": "warn", "detail": f"Сервер не переключился на WebSocket ({head[:40]!r}) — будет опрос"}
        payload = json.dumps({"auth": key}).encode()
        mask = os.urandom(4)
        length = bytes([0x80 | len(payload)]) if len(payload) < 126 else bytes([0x80 | 126]) + len(payload).to_bytes(2, "big")
        sock.sendall(b"\x81" + length + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        frame = sock.recv(2)
        sock.close()
        if len(frame) == 2 and frame[0] & 0x0F == 1:
            return {"title": title, "status": "ok", "detail": "Соединение установлено, состояние сцены пришло"}
        return {"title": title, "status": "warn", "detail": "Сервер закрыл соединение после входа — будет опрос"}
    except OSError as e:
        return {"title": title, "status": "warn", "detail": f"Не удалось подключиться ({e}) — пульт и телефоны перейдут на опрос"}


def main() -> int:
    env = read_env()
    port = env.get("HTTP_PORT") if env.get("SABYR_DOMAIN") else env.get("API_PORT", "8000")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", default=f"http://localhost:{port or 8000}")
    ap.add_argument("--key", default=env.get("STAGE_KEY", ""))
    ap.add_argument("--llm", action="store_true", help="один настоящий запрос к LLM (расходует лимит ключа)")
    args = ap.parse_args()
    base = args.url.rstrip("/")
    if not args.key:
        print("✗ Нет ключа ведущего: задайте STAGE_KEY в .env или передайте --key")
        return 1
    try:
        report = call(f"{base}/api/stage/health", args.key)
        stage = call(f"{base}/api/stage/current", args.key)
    except urllib.error.HTTPError as e:
        print(f"✗ {base} ответил {e.code}: {'неверный ключ ведущего' if e.code == 403 else e.reason}")
        return 1
    except (urllib.error.URLError, OSError) as e:
        print(f"✗ {base} не отвечает: {e}")
        return 1

    checks = report["checks"] + [websocket_check(base, stage["code"], args.key)]
    public = (stage.get("public_url") or "").rstrip("/")
    if public and public != base and urlparse(public).hostname not in ("localhost", "127.0.0.1"):
        # Адрес из QR: телефоны зала ходят через него, поэтому проверяем и страницу, и API, и WebSocket
        title = "Публичный адрес (QR для телефонов)"
        try:
            call(f"{public}/api/stage/health", args.key, timeout=20)
            ws = websocket_check(public, stage["code"], args.key)
            if ws["status"] == "ok":
                checks.append({"title": title, "status": "ok", "detail": f"{public} — API и WebSocket отвечают"})
            else:
                checks.append({"title": title, "status": "warn", "detail": f"{public} — API отвечает, WebSocket нет: "
                                                                           f"{ws['detail']}"})
        except (urllib.error.URLError, OSError) as e:
            checks.append({"title": title, "status": "fail",
                           "detail": f"{public} не отвечает ({e}). Туннель упал или адрес устарел — make tunnel"})
    if args.llm:
        probe = call(f"{base}/api/stage/health/llm", args.key, "POST")
        checks.append({"title": "Проба LLM настоящим запросом", "status": probe["status"], "detail": probe["detail"]})
    print(f"Стенд {base}\n")
    for c in checks:
        print(f" {MARK[c['status']]} {c['title']}\n     {c['detail']}")
    worst = "fail" if any(c["status"] == "fail" for c in checks) else "warn" if any(c["status"] == "warn" for c in checks) else "ok"
    print("\n" + {"ok": "Можно показывать.", "warn": "Можно показывать, но прочитайте строки с «!».",
                  "fail": "Показывать нельзя: исправьте строки с «✗»."}[worst])
    public = stage.get("public_url") or base
    print(f"Экран сцены: {base}/stage/   пульт: {base}/stage/control.html   ссылка добровольца: {public}{stage['join_path']}")
    u = urlparse(public)
    if u.hostname in ("localhost", "127.0.0.1"):
        print("\n! QR на экране сцены ведёт на localhost — телефоны его не откроют. Откройте пульт и экран сцены")
        print("  по адресу, доступному с телефонов, или задайте его в STAGE_PUBLIC_URL в .env:")
        for ip in lan_addresses():
            print(f"    в общей сети Wi-Fi:  http://{ip}:{u.port or 80}/stage/control.html")
        print("    через интернет:      make tunnel  (публичный адрес, QR перестроится сам)")
    return 1 if worst == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
