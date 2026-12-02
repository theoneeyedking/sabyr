#!/usr/bin/env python3
"""Нагрузочный прогон живого демо: зал сканирует QR одновременно с добровольцем.

    python scripts/stage_load.py [--url http://localhost:18080] [--key <STAGE_KEY>] [--spectators 30]

Доброволец входит первым (его сессия — на экране сцены), затем одновременно входят зрители. Каждый зритель
проверяет перевод, открывает диалог с помощником и отменяет перевод — это записи в реестр. В разгар этого
доброволец проходит свой сценарий: проверка перевода, отказ доверенного лица, второй акт.

Что измеряется: время входа и проверки перевода у зрителей, время добровольца, задержка от отказа до отметки
в блоке реестра и до второго акта, расход лимита LLM (зрители не должны тратить его вовсе).
Запросов к LLM за прогон — 2 (причины добровольца и второго акта). В конце демо сбрасывается.
"""
import argparse
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preflight import read_env  # noqa: E402

SIGNALS = {"on_call": True, "screen_share": False, "session_seconds": 45}


def main() -> int:
    env = read_env()
    port = env.get("HTTP_PORT") if env.get("SABYR_DOMAIN") else env.get("API_PORT", "8000")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", default=f"http://localhost:{port or 8000}")
    ap.add_argument("--key", default=env.get("STAGE_KEY", ""))
    ap.add_argument("--spectators", type=int, default=30)
    args = ap.parse_args()
    base = args.url.rstrip("/") + "/api"
    op = requests.Session()
    op.headers["X-Stage-Key"] = args.key

    def operator(method, path, **kw):
        r = op.request(method, base + path, timeout=60, **kw)
        return r.status_code, r.json()

    def usage() -> int:
        checks = operator("GET", "/stage/health")[1]["checks"]
        return next(c for c in checks if c["id"] == "llm").get("used", 0)

    def join(device):
        t0 = time.monotonic()
        r = requests.post(f"{base}/demo/{code}/join", json={"device_id": device}, timeout=60)
        r.raise_for_status()
        body = r.json()
        s = requests.Session()
        s.headers["Authorization"] = f"Token {body['token']}"
        return s, body, time.monotonic() - t0

    code = operator("GET", "/stage/current")[1]["code"]
    operator("POST", f"/stage/{code}/reset")
    used_before = usage()
    run = f"{int(time.time())}"

    volunteer, v_body, _ = join(f"volunteer-{run}")
    operator("POST", f"/stage/{code}/call", json={"on_call": True})

    joins, checks, errors, evicted = [], [], [], []
    lock = threading.Lock()

    def spectator(i):
        try:
            s, body, dt = join(f"spectator-{run}-{i}")
            t0 = time.monotonic()
            r = s.post(f"{base}/transfers/check", json={"recipient_account": body["recipient"], "amount": "1500000",
                                                        "signals": SIGNALS}, timeout=60)
            r.raise_for_status()
            dt_check = time.monotonic() - t0
            tid = r.json()["transfer_id"]
            a = s.post(f"{base}/assistant/message", json={"transfer_id": tid}, timeout=60)
            a.raise_for_status()
            provider = a.json()["provider"]
            s.post(f"{base}/transfers/confirm", json={"transfer_id": tid, "decision": "cancel"}, timeout=60).raise_for_status()
            with lock:
                joins.append(dt)
                checks.append(dt_check)
                if provider != "static":
                    errors.append(f"зритель {i}: помощник ответил через {provider}, а не заготовкой")
        except requests.HTTPError as e:
            with lock:
                # 401/404 посреди сценария — сессию завершили, освобождая место новым входам (предел сессий сцены)
                (evicted if e.response.status_code in (401, 404) else errors).append(f"зритель {i}: {e}")
        except Exception as e:  # noqa: BLE001
            with lock:
                errors.append(f"зритель {i}: {e}")

    pool = ThreadPoolExecutor(max_workers=args.spectators)
    futures = [pool.submit(spectator, i) for i in range(args.spectators)]
    time.sleep(0.5)   # зрители уже в пути — теперь доброволец

    t0 = time.monotonic()
    r = volunteer.post(f"{base}/transfers/check", json={"recipient_account": v_body["recipient"], "amount": "1500000",
                                                        "signals": SIGNALS}, timeout=60)
    r.raise_for_status()
    v_check = time.monotonic() - t0
    v_sources = [x["source"] for x in r.json()["risk"]["reasons"]]

    t_decline = time.monotonic()
    status, body = operator("POST", f"/stage/{code}/trusted", json={"decision": "decline"})
    if status != 200:
        errors.append(f"отказ с пульта: {status} {body}")
    flag_in_block = act_done = None
    act = None
    while time.monotonic() - t_decline < 180:
        if flag_in_block is None:
            pinned = operator("GET", f"/stage/{code}")[1]["pinned"]
            if any(f["status"] == "done" for f in pinned["ledger"]["flags"]):
                flag_in_block = time.monotonic() - t_decline
        if flag_in_block is not None:
            status, body = operator("POST", f"/stage/{code}/second-act")
            if status == 200:
                act_done = time.monotonic() - t_decline
                act = body["pinned"]["second_act"]
                break
        time.sleep(0.5)

    for f in futures:
        f.result()
    pool.shutdown()
    sessions = len(operator("GET", f"/stage/{code}")[1]["sessions"])
    used_after = usage()

    def line(title, values):
        if not values:
            return f"  {title}: нет данных"
        return f"  {title}: медиана {statistics.median(values):.2f} с, максимум {max(values):.2f} с ({len(values)} шт.)"

    print(f"Зрителей: {args.spectators}, сессий на сцене после прогона: {sessions}, "
          f"вытеснено самых старых сессий: {len(evicted)}")
    print(line("вход зрителя по QR", joins))
    print(line("проверка перевода у зрителя", checks))
    print(f"  доброволец: проверка перевода {v_check:.2f} с, причины: {', '.join(v_sources)}")
    print(f"  от отказа до отметки в блоке реестра: {'не дождались за 180 с' if flag_in_block is None else f'{flag_in_block:.1f} с'}")
    print(f"  от отказа до второго акта: {'не дождались' if act_done is None else f'{act_done:.1f} с'}"
          + (f" (риск {act['risk']['score']}, отметка из реестра: {'да' if act['from_ledger'] else 'нет'})" if act else ""))
    print(f"  запросов к LLM за прогон: {used_after - used_before} (ожидается 2: причины добровольца и второго акта)")
    for e in errors[:10]:
        print(f"  ✗ {e}")
    operator("POST", f"/stage/{code}/reset")
    ok = not errors and act is not None and act["from_ledger"]
    print("\nИтог: " + ("прогон прошёл" if ok else "есть ошибки"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
