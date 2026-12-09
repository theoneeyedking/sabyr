#!/usr/bin/env bash
# «Золотые» версии стенда: проверенное состояние, которое идёт на сцену, что бы ни происходило в main.
#
#   scripts/golden.sh tag     — пометить текущий коммит следующим тегом golden-N и сохранить собранные образы
#   scripts/golden.sh up      — поднять стенд строго из последнего золотого тега (make stage-up-golden)
#   scripts/golden.sh which   — какой тег последний и из каких образов сейчас работает стенд
#
# Как это устроено. Тег git фиксирует код, образы sabyr-backend / sabyr-web / sabyr-ledger-gateway получают тот же
# тег в Docker и копию в ~/.cache/sabyr-golden/<тег>.tar.gz. «up» распаковывает код тега в отдельный каталог
# (рабочее дерево не трогает), подставляет образы этого тега и запускает их под тем же именем проекта compose,
# то есть на тех же базе, Redis и сети Fabric. Поэтому миграции после золотого тега должны быть только
# добавляющими: новые таблицы или столбцы с null=True / db_default, иначе старый код не сможет писать в базу.
# Выбрать тег вручную: GOLDEN=golden-2 scripts/golden.sh up
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STORE="${SABYR_GOLDEN_DIR:-$HOME/.cache/sabyr-golden}"
IMAGES=(sabyr-backend sabyr-web sabyr-ledger-gateway)
FABRIC=(orderer.example.com peer0.org1.example.com peer0.org2.example.com)

latest_tag() { git -C "$ROOT" tag -l 'golden-*' --sort=-v:refname | head -1; }

cmd_tag() {
  if [ -n "$(git -C "$ROOT" status --porcelain)" ]; then
    echo "✗ В рабочем дереве есть незакоммиченные изменения — золотой тег ставится только на чистый коммит."; exit 1
  fi
  local last n tag
  last="$(latest_tag)"; n=$(( ${last#golden-} + 1 )); tag="golden-$n"
  # Образы собираются здесь же из помеченного коммита (с кэшем — секунды): тег кода и тег образов не разойдутся
  (cd "$ROOT" && docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile ledger build backend ledger-gateway web)
  for img in "${IMAGES[@]}"; do docker tag "$img:latest" "$img:$tag"; done
  mkdir -p "$STORE"
  echo "Сохраняю образы $tag в $STORE/$tag.tar.gz…"
  docker save "${IMAGES[@]/%/:$tag}" | gzip -1 > "$STORE/$tag.tar.gz.part"
  mv "$STORE/$tag.tar.gz.part" "$STORE/$tag.tar.gz"
  # тег git — последним: если сборка или сохранение не удались, золотого тега без образов не останется
  git -C "$ROOT" tag -a "$tag" -m "${GOLDEN_NOTE:-Проверенное состояние стенда}"
  echo "✓ $tag: коммит $(git -C "$ROOT" rev-parse --short "$tag^{commit}"), образы сохранены ($(du -h "$STORE/$tag.tar.gz" | cut -f1))."
}

cmd_which() {
  local tag; tag="$(latest_tag)"
  echo "Последний золотой тег: ${tag:-нет} ($(git -C "$ROOT" log -1 --format='%h %s' "${tag:-HEAD}" 2>/dev/null | cut -c1-90))"
  for c in sabyr-backend-1 sabyr-ws-1 sabyr-web-1 sabyr-ledger-gateway-1; do
    printf '  %-26s %s\n' "$c" "$(docker inspect -f '{{.Config.Image}}' "$c" 2>/dev/null || echo 'не запущен')"
  done
}

cmd_up() {
  local tag src org
  tag="${GOLDEN:-$(latest_tag)}"
  [ -n "$tag" ] || { echo "✗ Золотых тегов нет: scripts/golden.sh tag"; exit 1; }
  git -C "$ROOT" rev-parse -q --verify "$tag^{commit}" >/dev/null || { echo "✗ Тега $tag нет в репозитории."; exit 1; }
  [ -f "$ROOT/.env" ] || { echo "✗ Нет файла .env в $ROOT (скопируйте с рабочей копии)."; exit 1; }

  # Образы: уже в Docker → из сохранённого архива → сборка из кода тега
  src="$STORE/src/$tag"
  rm -rf "$src"; mkdir -p "$src"
  git -C "$ROOT" archive "$tag" | tar -x -C "$src"
  install -m 600 "$ROOT/.env" "$src/.env"

  # Ключи сети Fabric лежат вне git: берём у рабочей копии, а в чистой копии — у уже созданного шлюза
  org="$ROOT/ledger/network/fabric-samples/test-network/organizations"
  if [ ! -d "$org" ]; then
    org="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/crypto"}}{{.Source}}{{end}}{{end}}' sabyr-ledger-gateway-1 2>/dev/null || true)"
  fi
  [ -n "$org" ] && [ -d "$org" ] || { echo "✗ Не найдены ключи сети Fabric. Сеть создаётся один раз: make demo."; exit 1; }

  cat > "$src/docker-compose.golden.yml" <<YAML
# Создано scripts/golden.sh: образы строго из тега $tag
services:
  backend:
    image: sabyr-backend:$tag
  ws:
    image: sabyr-backend:$tag
  ledger-gateway:
    image: sabyr-ledger-gateway:$tag
    volumes: !override
      - "$org:/crypto:ro"
  web:
    image: sabyr-web:$tag
YAML
  local compose=(docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.golden.yml)
  cd "$src"

  local missing=0
  for img in "${IMAGES[@]}"; do docker image inspect "$img:$tag" >/dev/null 2>&1 || missing=1; done
  if [ "$missing" = 1 ] && [ -f "$STORE/$tag.tar.gz" ]; then
    echo "Загружаю образы $tag из архива…"; gunzip -c "$STORE/$tag.tar.gz" | docker load
  elif [ "$missing" = 1 ]; then
    echo "Образов $tag нет ни в Docker, ни в архиве — собираю из кода тега (несколько минут)…"
    "${compose[@]}" --profile ledger build backend ledger-gateway web
  fi

  echo "Стенд из $tag ($(git -C "$ROOT" rev-parse --short "$tag^{commit}"))…"
  docker start "${FABRIC[@]}" >/dev/null || { echo "✗ Сеть Fabric не создана. Один раз: make demo."; exit 1; }
  "${compose[@]}" --profile ledger up -d --no-build --wait db redis backend ws ledger-gateway
  "${compose[@]}" --profile ledger up -d --no-build web

  # Публичный адрес: работающий туннель не трогаем — адрес в QR остаётся прежним
  local profile=tunnel
  grep -qsE '^CLOUDFLARE_TUNNEL_TOKEN=.+' .env && profile=tunnel-named
  if [ -z "$(docker ps -q -f name="sabyr-$profile-1" -f status=running)" ]; then
    "${compose[@]}" --profile "$profile" up -d --no-build "$profile"
  fi
  if [ "${GOLDEN_NO_TUNNEL:-0}" != 1 ]; then python3 scripts/stage_public.py || true; fi
  echo "$tag" > "$STORE/current"
  python3 scripts/preflight.py
  echo
  echo "На стенде — $tag. Вернуться к рабочей версии: make stage-up"
}

case "${1:-}" in
  tag) cmd_tag ;;
  up) cmd_up ;;
  which) cmd_which ;;
  *) sed -n '2,7p' "$0"; exit 1 ;;
esac
