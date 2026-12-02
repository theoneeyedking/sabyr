#!/usr/bin/env python3
"""Ждёт адрес временного туннеля (make tunnel) и печатает ссылки для показа."""
import re
import subprocess
import sys
import time

COMPOSE = ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.prod.yml", "--profile", "tunnel"]


def main() -> int:
    print("Жду адрес туннеля…")
    url = ""
    for _ in range(40):
        logs = subprocess.run(COMPOSE + ["logs", "tunnel"], capture_output=True, text=True).stdout
        found = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", logs)
        if found:
            url = found[-1]
            break
        time.sleep(1)
    if not url:
        print("Адрес не получен. Журнал: docker compose -f docker-compose.yml -f docker-compose.prod.yml "
              "--profile tunnel logs tunnel")
        return 1
    print(f"Адрес для телефонов: {url}")
    print(f"  пульт:        {url}/stage/control.html   (ключ ведущего — STAGE_KEY из .env)")
    print(f"  экран сцены:  {url}/stage/")
    print(f"  готовность:   python3 scripts/preflight.py --url {url}")
    print("Стенд сейчас открыт в интернет. Закрыть: make tunnel-stop")
    return 0


if __name__ == "__main__":
    sys.exit(main())
