"""B4: сравнение модели по умолчанию и быстрой (claude-haiku-5-5) на примерах причин риска, kz и ru.

    docker exec -i -e B4_N=20 sabyr-backend-1 python manage.py shell < scripts/b4_compare.py > b4.json

Идёт через обычного провайдера: каждый пример — один запрос на модель, вызовы считаются в суточном лимите
(20 примеров = 40 запросов). 10.12 прогнано 5 примеров на модель — итог в docs/final-runbook.md."""
import itertools, json, sys, time

from django.conf import settings

from assistant import reasons as R
from sabyr_ml.reasons import REASONS

F = {"ledger_flag": 1, "s_on_call": 1, "s_screen_share": 1, "s_recent_loan": 1, "s_amount_to_loan": 0.9,
     "s_new_recipient": 1, "s_night": 1, "s_session_seconds": 20, "r_new_sender_share": 0.9, "r_unique_senders": 9,
     "r_cashout_median_min": 12, "r_in_24h": 7, "r_complaints": 2, "g_dist_to_drop": 1}
CODES = list(REASONS)
SCHEMES = ["safe_account", "fake_shop", "investment", "relative", "courier"]
examples = []
import os
for i in range(int(os.environ.get("B4_FROM", "0")), int(os.environ.get("B4_N", "20"))):
    f = dict(F, s_amount_ratio=[5, 12, 71, 38, 9][i % 5], r_age_days=[2, 4, 11, 19, 27][i % 5])
    if i % 2:
        f["s_amount_to_loan"] = 0.2
    codes = [CODES[(i * 3 + k * 5) % len(CODES)] for k in range(3)]
    codes = list(dict.fromkeys(codes))
    rs = [{"code": c, "ru": REASONS[c][2](f), "kz": REASONS[c][3](f), "weight": 1.0} for c in codes]
    examples.append((rs, SCHEMES[i % 5], [45000, 250000, 1500000, 3200000, 780000][i % 5], "high" if i % 3 else "medium"))

MODELS = ["", "claude-haiku-5-5"]
out = {}
for model in MODELS:
    settings.LLM_MODEL = model
    rows = []
    for rs, scheme, amount, level in examples:
        t0 = time.time()
        got = R.humanize([dict(r) for r in rs], scheme, amount, level)
        rows.append({"s": round(time.time() - t0, 2), "reasons": [
            {"code": g["code"], "source": g["source"], "ru": g["ru"], "kz": g["kz"], "tpl_kz": g["template"]["kz"]} for g in got]})
    out[model or "default"] = rows
print(json.dumps(out, ensure_ascii=False, indent=1))
