#!/usr/bin/env bash
# D9. Проверки на отказ (make stage-chaos): посреди сценария по очереди останавливаются реестр Fabric, языковая
# модель и сервер WebSocket; стенд должен показать понятный запасной путь, а не ошибку. Сценарий ведёт
# mobile/e2e/chaos.js, этот скрипт по его сигналу роняет и поднимает части стенда.
#
#   scripts/chaos.sh [ledger] [llm] [ws]     — без аргументов все три
#
# Как «умирает» модель: в контейнере backend адрес API модели направляется в никуда (запросы зависают) — это
# тот же отказ, что обрыв интернета. К модели проверки не обращаются (кроме одной попытки, которая зависает).
# В день показа после `make demo-reset` не запускать: проверки оставляют переводы и отметки в реестре.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
KEY="$(grep -E '^STAGE_KEY=' .env | cut -d= -f2-)"
PORT="$(grep -E '^HTTP_PORT=' .env | cut -d= -f2-)"
URL="${STAGE_URL:-http://localhost:${PORT:-80}}"
FABRIC=(sabyr-ledger-gateway-1 peer0.org1.example.com peer0.org2.example.com orderer.example.com)
LLM_HOST="${CHAOS_LLM_HOST:-api.anthropic.com}"
SIG="$(mktemp -d)"; chmod 777 "$SIG"
OUT="$ROOT/mobile/e2e/chaos-shots"; mkdir -p "$OUT"
docker image inspect sabyr-pw-net >/dev/null 2>&1 || docker build -q -t sabyr-pw-net -f mobile/e2e/Dockerfile.field mobile/e2e

kill_part() {
  case "$1" in
    ledger) docker stop -t 2 "${FABRIC[@]}" >/dev/null ;;
    ws)     docker stop -t 2 sabyr-ws-1 >/dev/null ;;
    llm)    docker exec -u root sabyr-backend-1 sh -c "grep -q '^203.0.113.1 ' /etc/hosts || echo '203.0.113.1 $LLM_HOST' >> /etc/hosts" ;;
  esac
}
restore_part() {
  case "$1" in
    ledger) docker start orderer.example.com peer0.org1.example.com peer0.org2.example.com >/dev/null; sleep 6
            docker start sabyr-ledger-gateway-1 >/dev/null ;;
    ws)     docker start sabyr-ws-1 >/dev/null ;;
    llm)    docker exec -u root sabyr-backend-1 sh -c "grep -v '^203.0.113.1 ' /etc/hosts > /tmp/hosts.clean; cat /tmp/hosts.clean > /etc/hosts; true" ;;
  esac
}

# прервали посреди проверки (Ctrl+C, сбой) — стенд не должен остаться без реестра, сокета или модели
current=""
cleanup() { [ -n "$current" ] && restore_part "$current" 2>/dev/null; current=""; }
trap cleanup EXIT
trap 'cleanup; exit 130' INT TERM

fail=0
for mode in "${@:-ledger llm ws}"; do for m in $mode; do
  current="$m"; S="$SIG/$m"; mkdir -p "$S"; chmod 777 "$S"      # у каждой проверки свой каталог сигналов
  docker run --rm --network host -v "$ROOT":/w:ro -v "$OUT":/shots -v "$S":/sig -w /w/mobile \
    -e STAGE_URL="$URL" -e STAGE_KEY="$KEY" -e CHAOS="$m" -e CHAOS_SIG=/sig -e CHAOS_SHOTS=/shots \
    sabyr-pw-net sh -c 'node e2e/chaos.js; echo $? > /sig/exit' 2>&1 | grep -vF "$KEY" &
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    if [ -f "$S/kill" ] && [ ! -f "$S/killed" ]; then kill_part "$m"; touch "$S/killed"; fi
    if [ -f "$S/restore" ] && [ ! -f "$S/restored" ]; then restore_part "$m"; touch "$S/restored"; fi
    sleep 0.3
  done
  wait "$pid"
  [ "$(cat "$S/exit" 2>/dev/null)" = 0 ] || fail=1
  restore_part "$m" 2>/dev/null   # на случай, если сценарий упал раньше сигнала «поднять»
  current=""
done; done
[ "$fail" = 0 ] && echo "✓ Все проверки на отказ пройдены" || echo "✗ Есть проверки на отказ с ошибкой — снимки в mobile/e2e/chaos-shots"
exit "$fail"
