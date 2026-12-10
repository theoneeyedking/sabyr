# Sabyr — команды для демо и разработки.
COMPOSE ?= docker compose
PY ?= .venv/bin/python

.PHONY: demo demo-reset demo-check up down seed ledger-up ledger-down test test-ml test-backend test-chaincode train openapi logs demo-start ledger-start refresh-graph preflight stage-load stage-up stage-down tunnel tunnel-stop apk stage-up-golden golden-tag golden-which stage-runs stage-crowd sdk test-sdk tunnel-watch tunnel-watch-stop final-check voice-up stage-lan stage-clean handout stage-chaos rehearsal-log show-day morning-pdf others-stop others-start

demo: .env ledger-up ## Всё для демо одной командой
	$(COMPOSE) --profile ledger up -d --build
	$(MAKE) seed
	@echo ""
	@echo "Готово:"
	@echo "  API и Swagger          http://localhost:8000/api/docs"
	@echo "  Обозреватель реестра   http://localhost:8090"
	@echo "  Мобильное приложение   cd mobile && npm install && npx expo start"

demo-reset: .env ## Чистый лист для повторного показа: новый реестр Fabric и свежие данные
	$(COMPOSE) --profile ledger stop ledger-gateway
	./ledger/network/down.sh
	./ledger/network/up.sh
	$(COMPOSE) --profile ledger up -d --force-recreate ledger-gateway
	$(COMPOSE) up -d --wait db backend   # после перезагрузки машины backend может быть остановлен
	$(MAKE) seed

demo-start: .env ledger-start ## Поднять стенд после перезагрузки, ничего не стирая (реестр и данные остаются)
	$(COMPOSE) --profile ledger up -d --wait db redis backend ws ledger-gateway

demo-check: ## Сценарий демо по HTTP против запущенного стенда
	$(PY) scripts/demo_check.py

preflight: ## Готовность стенда к показу (backend, данные, Redis, WebSocket, реестр, лимит LLM)
	python3 scripts/preflight.py

stage-load: ## Нагрузочный прогон живого демо: 30 зрителей одновременно с добровольцем (2 запроса к LLM)
	python3 scripts/stage_load.py

PROD_COMPOSE = docker compose -f docker-compose.yml -f docker-compose.prod.yml
# Постоянный туннель включается сам, если в .env есть CLOUDFLARE_TUNNEL_TOKEN (см. docs/tunnel.md)
TUNNEL = $(if $(shell grep -sE '^CLOUDFLARE_TUNNEL_TOKEN=.+' .env),tunnel-named,tunnel)

stage-up: .env ## Весь стенд живого демо одной командой: реестр, сервер, публичный адрес, QR, проверка готовности
	$(MAKE) demo-start COMPOSE="$(PROD_COMPOSE)"
	$(PROD_COMPOSE) --profile ledger up -d web
	@# сервис речи поднимается, только если голоса уже скачаны: без него нет лишь кнопки «Прослушать»
	@if [ -s "$$HOME/.cache/sabyr-piper/kk_KZ-issai-high.onnx" ]; then $(PROD_COMPOSE) --profile voice up -d tts || echo "· сервис речи не поднят — кнопки «Прослушать» не будет (make voice-up)"; else echo "· сервис речи не поднят: голоса не скачаны (make voice-up)"; fi
	$(MAKE) tunnel
	$(MAKE) tunnel-watch
	python3 scripts/preflight.py

stage-up-golden: .env ## Стенд строго из последнего золотого тега (проверенная версия для сцены), main не важен
	scripts/golden.sh up

show-day: .env ## Утро показа одной командой: чистый лист, золотая версия, сторож туннеля, последняя проверка
	@# порядок важен: сброс поднимает backend из текущих образов, золотая версия после него подставляет проверенные
	@# первым делом освобождаем память: чужие контейнеры останавливаются (не удаляются), вернуть — make others-start
	scripts/others.sh stop
	$(MAKE) demo-reset COMPOSE="$(PROD_COMPOSE)"
	$(MAKE) stage-up-golden
	$(MAKE) tunnel-watch
	$(MAKE) final-check

others-stop: ## Показать и остановить все контейнеры Docker, кроме стенда Sabyr (данные не удаляются)
	scripts/others.sh stop

others-start: ## Поднять обратно контейнеры, остановленные командой others-stop или show-day
	scripts/others.sh start

morning-pdf: ## Утренняя карточка для печати: docs/MORNING.md → docs/MORNING.pdf (в Docker)
	scripts/morning_pdf.sh

golden-tag: ## Пометить текущий коммит и собранные образы следующим золотым тегом golden-N
	scripts/golden.sh tag

golden-which: ## Какой золотой тег последний и из каких образов работает стенд
	scripts/golden.sh which

stage-runs: ## Пять полных прогонов живого демо через публичный адрес (движки iPhone и Android) — перед золотым тегом
	scripts/stage_runs.sh

stage-crowd: ## 15 телефонов одновременно через публичный адрес
	scripts/stage_runs.sh crowd

stage-down: tunnel-stop ## Закрыть публичный адрес (стенд продолжает работать на этой машине)

tunnel: tunnel-watch-stop ## Публичный адрес для телефонов (Cloudflare Tunnel) и QR из него. Открывает стенд в интернет!
	$(PROD_COMPOSE) --profile $(TUNNEL) up -d --no-deps --force-recreate $(TUNNEL)
	@python3 scripts/stage_public.py

sdk: ## Скопировать SDK и пример в mobile/public/sdk — оттуда их раздаёт стенд (/sdk/example/?code=…)
	mkdir -p mobile/public/sdk/example
	cp sdk/sabyr-sdk.js sdk/sabyr-sdk.d.ts mobile/public/sdk/
	cp sdk/example/index.html mobile/public/sdk/example/index.html

test-sdk: ## Тесты SDK (node --test, в сеть не ходят)
	cd sdk && node --test test/sdk.test.js

voice-up: ## Сервис речи для кнопки «Прослушать» (флаг assistant_voice); голоса — scripts/tts_voices.sh
	scripts/tts_voices.sh
	$(PROD_COMPOSE) --profile voice up -d --build tts

WATCH_DIR = $(HOME)/.cache/sabyr
tunnel-watch: ## Сторож туннеля в фоне: сам перезапускает упавший туннель и обновляет QR (журнал — ~/.cache/sabyr/tunnel-watch.log)
	@mkdir -p $(WATCH_DIR)
	@if [ -f $(WATCH_DIR)/tunnel-watch.pid ] && kill -0 "$$(cat $(WATCH_DIR)/tunnel-watch.pid)" 2>/dev/null; then \
	  echo "Сторож туннеля уже работает (pid $$(cat $(WATCH_DIR)/tunnel-watch.pid))"; \
	else \
	  nohup python3 scripts/tunnel_watch.py >> $(WATCH_DIR)/tunnel-watch.log 2>&1 & echo $$! > $(WATCH_DIR)/tunnel-watch.pid; \
	  echo "Сторож туннеля запущен (pid $$(cat $(WATCH_DIR)/tunnel-watch.pid)), журнал: $(WATCH_DIR)/tunnel-watch.log"; \
	fi

tunnel-watch-stop: ## Остановить сторожа туннеля
	@if [ -f $(WATCH_DIR)/tunnel-watch.pid ]; then kill "$$(cat $(WATCH_DIR)/tunnel-watch.pid)" 2>/dev/null || true; \
	  : > $(WATCH_DIR)/tunnel-watch.pid; echo "Сторож туннеля остановлен"; fi

stage-lan: tunnel-watch-stop ## План Б без интернета: QR ведёт на адрес ноутбука в сети точки доступа
	python3 scripts/stage_lan.py

stage-clean: ## Убрать демо-сессии старше 12 часов (остатки репетиций); на показе — «Сброс» на пульте
	$(PROD_COMPOSE) exec -T backend python manage.py cleanup_demo_sessions --hours 12

handout: ## Раздатка для жюри: одна страница A4 на русском и казахском → docs/handout/*.pdf (в Docker)
	docker run --rm -u "$$(id -u):$$(id -g)" -e HOME=/tmp -e HANDOUT_CONTACTS -e HANDOUT_PITCH_URL -e HANDOUT_REPO_URL \
	  -v "$(CURDIR)":/w -w /w python:3.12-slim sh -c "pip install -q --user fpdf2==2.8.3 qrcode==8.0 pillow && python scripts/handout.py"

stage-chaos: ## Проверки на отказ: посреди сценария останавливаются реестр, модель и WebSocket — стенд показывает запасной путь
	scripts/chaos.sh

rehearsal-log: ## Дописать времена сцен из репетиций режиссёра в docs/rehearsal-log.md
	python3 scripts/rehearsal_log.py

final-check: ## Последняя проверка перед выходом на сцену: версия, стенд, адрес, сторож, питание, запасная запись
	python3 scripts/final_check.py

tunnel-stop: tunnel-watch-stop ## Закрыть публичный адрес
	$(PROD_COMPOSE) --profile tunnel --profile tunnel-named stop tunnel tunnel-named
	@python3 scripts/stage_public.py --clear

apk: ## APK для Android без SDK на машине: make apk API=http://<IP ноутбука>:18080 (около 5 минут)
	scripts/build_apk.sh "$(API)"

up: .env ## Только БД и backend (без реестра)
	$(COMPOSE) up -d --build

seed: ## Данные демо-сценария (Гульнара, Данияр, Айдос, дроп-счёт)
	$(COMPOSE) exec -T backend python manage.py seed_demo

ledger-up: ## Сеть Fabric: 2 организации, канал и чейнкод sabyr
	./ledger/network/up.sh

ledger-start: ## Запустить остановленную сеть Fabric с прежними данными (после перезагрузки машины)
	docker start orderer.example.com peer0.org1.example.com peer0.org2.example.com

ledger-down:
	./ledger/network/down.sh

down: ## Остановить всё
	$(COMPOSE) --profile ledger --profile own-llm down -v
	./ledger/network/down.sh

.env:
	cp .env.example .env
	@echo "Создан .env из .env.example — поменяйте пароли и добавьте LLM_API_KEY"

test: test-ml test-backend test-chaincode ## Все тесты

test-ml:
	cd ml && ../$(PY) -m pytest -q

test-backend: ## Нужен PostgreSQL (docker compose up -d db) и DATABASE_URL с хостом localhost
	cd backend && ../$(PY) -m pytest -q

test-chaincode: ## Без Go на машине тесты идут в контейнере (ledger/network/tools/go)
	cd ledger/chaincode/sabyr && if command -v go >/dev/null; then go test ./...; else ../../network/tools/go test ./...; fi

train: ## Сгенерировать синтетику и обучить модель риска
	$(PY) -m sabyr_ml.datagen --out ml/data
	rm -f ml/data/frame.parquet
	$(PY) -m sabyr_ml.train

refresh-graph: ## Пересчитать графовые признаки (можно по расписанию)
	$(COMPOSE) exec -T backend python manage.py refresh_graph

openapi:
	cd backend && ../$(PY) manage.py spectacular --file ../docs/openapi.yaml

logs:
	$(COMPOSE) --profile ledger logs -f --tail 50
