#!/usr/bin/env bash
# Чужие контейнеры Docker на время показа: освободить память и процессор ноутбука.
#
#   scripts/others.sh list    — что работает помимо стенда Sabyr
#   scripts/others.sh stop    — показать список и остановить всё, кроме Sabyr (make others-stop; входит в make show-day)
#   scripts/others.sh start   — поднять обратно ровно то, что было остановлено (make others-start)
#
# Контейнеры только останавливаются (docker stop): сами они, их тома и данные остаются на месте.
# Список остановленных лежит в ~/.cache/sabyr/others-stopped.txt и дополняется при повторной остановке.
# Стенд Sabyr — это проект compose «sabyr» и сеть Fabric (имена с example.com, включая чейнкод dev-peer…).
set -euo pipefail

STORE="${SABYR_STATE_DIR:-$HOME/.cache/sabyr}"
LIST="$STORE/others-stopped.txt"
mkdir -p "$STORE"

others() {
  docker ps --format '{{.Names}}|{{.Label "com.docker.compose.project"}}' \
    | awk -F'|' '$2 != "sabyr" && $1 !~ /example\.com/ { print $1 }' | sort
}

case "${1:-}" in
  list)
    others ;;
  stop)
    names=()
    while IFS= read -r n; do
      # контейнер, запущенный с --rm, при остановке удалился бы — такие не трогаем
      if [ "$(docker inspect -f '{{.HostConfig.AutoRemove}}' "$n" 2>/dev/null)" = true ]; then
        echo "· пропускаю $n: запущен с --rm, при остановке был бы удалён"
      else names+=("$n"); fi
    done < <(others)
    if [ "${#names[@]}" = 0 ]; then echo "Кроме Sabyr, в Docker ничего не работает."; exit 0; fi
    echo "Останавливаю ${#names[@]} контейнеров, не относящихся к Sabyr (данные не трогаю):"
    printf '  %s\n' "${names[@]}"
    printf '%s\n' "${names[@]}" >> "$LIST"; sort -u -o "$LIST" "$LIST"
    docker stop "${names[@]}" >/dev/null
    echo "✓ Остановлено. Вернуть после показа: make others-start" ;;
  start)
    if [ ! -s "$LIST" ]; then echo "Список остановленных пуст — возвращать нечего."; exit 0; fi
    mapfile -t names < "$LIST"
    echo "Запускаю ${#names[@]} контейнеров, остановленных перед показом:"
    failed=0
    for n in "${names[@]}"; do
      if docker start "$n" >/dev/null 2>&1; then echo "  ✓ $n"; else echo "  ✗ $n — не запустился (docker start $n)"; failed=1; fi
    done
    if [ "$failed" = 0 ]; then : > "$LIST"; echo "✓ Всё поднято."; else echo "! Часть не запустилась — список сохранён: $LIST"; exit 1; fi ;;
  *)
    sed -n '2,6p' "$0"; exit 1 ;;
esac
