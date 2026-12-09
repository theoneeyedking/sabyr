#!/usr/bin/env bash
# Полный показ через режиссёра: 12 сцен, робот-ведущий и робот-доброволец (mobile/e2e/full_show.js).
#
#   scripts/full_show.sh                  — один показ, проектор 1280×720
#   SIZE=1024x768 scripts/full_show.sh    — проектор 4:3
#   NET=1 scripts/full_show.sh            — плохая сеть: 150 мс, потери 2 %, обрыв 10 с в сцене 4
#   BACKUP=3,5 scripts/full_show.sh       — в этих сценах проверить «Запасной кадр»
#   SAVE=1 scripts/full_show.sh           — после чистого показа: docs/backup/full-show.mp4 (проектор и телефон рядом)
#                                           и запасные кадры сцен 3–10 в mobile/public/stage/backup/
#
# Зал (телефоны) ходит по публичному адресу из QR, окно режиссёра — по localhost, как на сцене.
# Итог каждого показа — mobile/e2e/show-out/<метка>/result.json и снимки сцен. Настоящих запросов к LLM — 2–3.
# В день показа после `make demo-reset` не запускать.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
KEY="$(grep -E '^STAGE_KEY=' .env | cut -d= -f2-)"
PORT="$(grep -E '^HTTP_PORT=' .env | cut -d= -f2-)"
[ -n "$KEY" ] || { echo "✗ Нет STAGE_KEY в .env"; exit 1; }
URL="${STAGE_URL:-$(curl -fsS -H "X-Stage-Key: $KEY" "http://localhost:${PORT:-80}/api/stage/current" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin).get("public_url") or "")')}"
[ -n "$URL" ] || URL="http://localhost:${PORT:-80}"
docker image inspect sabyr-pw-net >/dev/null 2>&1 || docker build -q -t sabyr-pw-net -f mobile/e2e/Dockerfile.field mobile/e2e
TAG="${TAG:-$(date +%m%d-%H%M%S)}"
OUT="$ROOT/mobile/e2e/show-out/$TAG"; mkdir -p "$OUT"; chmod 777 "$OUT"

if [ -n "${NET:-}" ]; then
  # своя сеть контейнера: tc и iptables портят связь только ему, а не ноутбуку
  NETARGS=(--cap-add NET_ADMIN --add-host host.docker.internal:host-gateway -e SHOW_NET=1 -e DIRECTOR_URL="http://host.docker.internal:${PORT:-80}")
else
  NETARGS=(--network host -e DIRECTOR_URL="http://localhost:${PORT:-80}")
fi
docker run --rm "${NETARGS[@]}" -v "$ROOT":/w:ro -v "$OUT":/out -w /w/mobile \
  -e STAGE_URL="$URL" -e STAGE_KEY="$KEY" -e SHOW_OUT=/out -e SHOW_SIZE="${SIZE:-1280x720}" \
  ${BACKUP:+-e SHOW_BACKUP="$BACKUP"} ${PHONE:+-e SHOW_PHONE="$PHONE"} ${SKIP:+-e SHOW_SKIP="$SKIP"} \
  sabyr-pw-net sh -c 'node e2e/full_show.js; echo $? > /out/exit; chmod -R a+rwX /out' 2>&1 | grep -vF "$KEY"
code="$(cat "$OUT/exit" 2>/dev/null || echo 1)"
echo "Снимки и итог: mobile/e2e/show-out/$TAG"

if [ "$code" = 0 ] && [ -n "${SAVE:-}" ]; then
  python3 scripts/full_show_cut.py "$OUT" || code=1
fi
exit "$code"
