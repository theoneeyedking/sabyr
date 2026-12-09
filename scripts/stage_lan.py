#!/usr/bin/env python3
"""План Б: интернета нет — стенд по локальной сети точки доступа, QR ведёт на адрес ноутбука.

    make stage-lan          (или python3 scripts/stage_lan.py [--ip 192.168.43.10])

Когда пригодится: мобильный интернет на площадке пропал или туннель не поднимается. Ноутбук и телефоны
подключаются к одной точке доступа (раздаёт любой телефон; интернет у неё может не работать — нужна только
общая сеть). Скрипт находит адрес ноутбука в этой сети, проверяет, что стенд по нему отвечает, записывает
его в QR и останавливает сторожа туннеля (чинить нечего). Вернуться к интернету — `make stage-up`.

Без интернета не отвечает внешняя модель: причины риска и ответы помощника — заготовленные (тот же путь, что
при сбое модели), всё остальное — оценка риска, пауза, доверенное лицо, реестр — работает на ноутбуке.
"""
import argparse
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_public as sp  # noqa: E402

SKIP = ("lo", "docker", "br-", "veth", "virbr", "tun", "tailscale")


def candidates() -> list[tuple[str, str]]:
    """(интерфейс, адрес) настоящих сетей ноутбука: Wi-Fi и кабель, без мостов Docker."""
    out = subprocess.run(["ip", "-4", "-o", "addr", "show", "scope", "global"], capture_output=True, text=True).stdout
    found = []
    for line in out.splitlines():
        parts = line.split()
        name, addr = parts[1], parts[3].split("/")[0]
        if not name.startswith(SKIP):
            found.append((name, addr))
    # Wi-Fi — первым: точка доступа почти всегда раздаётся по нему
    return sorted(found, key=lambda x: (not x[0].startswith("wl"), x[0]))


def answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/health", timeout=5) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


def main() -> int:
    env = sp.read_env()
    port = env.get("HTTP_PORT") if env.get("SABYR_DOMAIN") else env.get("API_PORT", "8000")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ip", default="", help="адрес ноутбука в сети точки доступа; по умолчанию находится сам")
    args = ap.parse_args()
    key, local = env.get("STAGE_KEY", ""), f"http://localhost:{port or 8000}"
    if not key:
        print("✗ Нет STAGE_KEY в .env")
        return 1
    try:
        code = sp.api(local, key, "/stage/current")["code"]
    except (urllib.error.URLError, OSError) as e:
        print(f"✗ Стенд {local} не отвечает: {e}. Сначала: make demo-start (интернет для этого не нужен)")
        return 1
    found = [("вручную", args.ip)] if args.ip else candidates()
    if not found:
        print("✗ Ноутбук не подключён ни к одной сети. Подключите его к точке доступа телефона и повторите.")
        return 1
    name, ip = found[0]
    url = f"http://{ip}:{port}"
    if not answers(url):
        print(f"✗ Стенд не отвечает по адресу {url}. Проверьте, что web запущен (make demo-start) и порт {port} не закрыт.")
        return 1
    sp.api(local, key, f"/stage/{code}/settings", {"public_url": url})
    print(f"✓ QR теперь ведёт на {url} (сеть «{name}»).")
    if len(found) > 1:
        print("  Другие сети ноутбука: " + ", ".join(f"{n} {a}" for n, a in found[1:]) + " — выбрать: --ip <адрес>")
    print("  Телефоны жюри должны быть в ТОЙ ЖЕ сети Wi-Fi, что и ноутбук: назовите залу имя и пароль точки доступа.")
    print(f"  Проверка с телефона: {url}/health → «ok». Экран сцены и пульт — как раньше, на ноутбуке.")
    print("  Модель без интернета не отвечает: причины и помощник — заготовленные тексты, это штатный запасной путь.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
