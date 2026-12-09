#!/usr/bin/env bash
# Серия полных прогонов живого демо через ПУБЛИЧНЫЙ адрес (туннель) — проверка перед золотым тегом.
#
#   scripts/stage_runs.sh            — 5 прогонов: iPhone 15, Pixel 7, iPhone SE, iPhone 15, Pixel 7
#   scripts/stage_runs.sh crowd      — 15 телефонов одновременно, каждый в своей сессии
#   RUNS="iPhone SE,Pixel 7" scripts/stage_runs.sh   — свой набор устройств
#   scripts/stage_runs.sh feature <флаг…>            — приёмка новых функций с включённым флагом (e2e/features.js)
#
# Движки WebKit и Chromium из образа Playwright (sabyr-pw-net, собирается сам из mobile/e2e/Dockerfile.field).
# Каждый прогон: вход по QR → звонок → перевод → пауза → отказ доверенного лица → «Акт 2» → сброс.
# Прогон сессии «на экране» обращается к LLM (2–3 запроса): серия из пяти — до 15 запросов из суточного лимита.
# Код возврата 0 — все прогоны чистые. Ключ ведущего в вывод не попадает.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
KEY="$(grep -E '^STAGE_KEY=' .env | cut -d= -f2-)"
PORT="$(grep -E '^HTTP_PORT=' .env | cut -d= -f2-)"
[ -n "$KEY" ] || { echo "✗ Нет STAGE_KEY в .env"; exit 1; }
URL="${STAGE_URL:-$(curl -fsS -H "X-Stage-Key: $KEY" "http://localhost:${PORT:-80}/api/stage/current" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin).get("public_url") or "")')}"
[ -n "$URL" ] || { echo "✗ Публичного адреса нет: make stage-up (или STAGE_URL=http://localhost:${PORT:-80})"; exit 1; }
docker image inspect sabyr-pw-net >/dev/null 2>&1 || docker build -q -t sabyr-pw-net -f mobile/e2e/Dockerfile.field mobile/e2e
OUT="${RUNS_OUT:-$ROOT/mobile/e2e/field-shots}"; mkdir -p "$OUT"

field() {  # field <метка> <переменные окружения…>
  local tag="$1"; shift
  docker run --rm --network host -v "$ROOT":/w:ro -v "$OUT":/shots -w /w/mobile \
    -e STAGE_URL="$URL" -e STAGE_KEY="$KEY" -e FIELD_SHOTS=/shots -e FIELD_TAG="$tag" "$@" \
    sabyr-pw-net node e2e/stage_field.js 2>&1 | grep -vF "$KEY"
}

echo "Стенд: $URL"
fail=0
if [ "${1:-}" = feature ]; then
  shift
  mkdir -p "$ROOT/mobile/e2e/feature-shots"
  docker run --rm --network host -v "$ROOT":/w:ro -v "$ROOT/mobile/e2e/feature-shots":/shots -w /w/mobile \
    -e STAGE_URL="$URL" -e STAGE_KEY="$KEY" -e FEATURE_OUT=/shots ${FEATURE_DEVICES:+-e FEATURE_DEVICES="$FEATURE_DEVICES"} \
    sabyr-pw-net node e2e/features.js "$@" 2>&1 | grep -vF "$KEY"
  [ "${PIPESTATUS[0]}" = 0 ] || fail=1
elif [ "${1:-}" = crowd ]; then
  field crowd -e FIELD_CROWD="${CROWD:-15}" | tail -n 25; [ "${PIPESTATUS[0]}" = 0 ] || fail=1
else
  IFS=, read -ra devs <<< "${RUNS:-iPhone 15,Pixel 7,iPhone SE,iPhone 15,Pixel 7}"
  i=0
  for d in "${devs[@]}"; do
    i=$((i+1)); echo "=== прогон $i из ${#devs[@]}: $d"
    field "run$i" -e FIELD_DEVICES="$d" | grep -E "✗|!|Итог|итог|пауз|отказ|Акт|ошиб" | cut -c1-170 | tail -n 12
    [ "${PIPESTATUS[0]}" = 0 ] || { fail=1; echo "✗ прогон $i не прошёл"; }
  done
fi
[ "$fail" = 0 ] && echo "✓ Все прогоны чистые" || echo "✗ Есть неудачные прогоны"
exit "$fail"
