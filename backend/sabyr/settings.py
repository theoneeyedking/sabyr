"""Настройки Django для Sabyr. Все секреты приходят из переменных окружения (.env)."""
import os
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(int(default))).lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "bank",
    "risk",
    "intervention",
    "assistant",
    "trusted",
    "ledgerclient",
    "stage",
    "flags",
    "features",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "sabyr.middleware.SimpleCorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "sabyr.ratelimit.RateLimitMiddleware",
]

ROOT_URLCONF = "sabyr.urls"
WSGI_APPLICATION = "sabyr.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    }
]

DATABASES = {
    "default": dj_database_url.config(
        default=os.environ.get("DATABASE_URL", "postgres://sabyr:sabyr@localhost:5432/sabyr"),
        conn_max_age=60,
    )
}

LANGUAGE_CODE = "ru"
TIME_ZONE = "Asia/Almaty"
USE_I18N = False
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["bank.auth.ClientTokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "sabyr.api.exception_handler",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Sabyr API",
    "DESCRIPTION": "Защита клиента от социальной инженерии перед переводом денег.",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    # одинаковое поле decision у ответа доверенного лица и у пульта сцены — одно перечисление
    "ENUM_NAME_OVERRIDES": {"TrustedDecisionEnum": ["approve", "decline"]},
}

# --- Sabyr ---
SABYR = {
    "RISK_WARN_THRESHOLD": 40,   # риск < 40 — перевод проходит
    "RISK_BLOCK_THRESHOLD": 70,  # риск > 70 — пауза + доверенное лицо
    "COOLDOWN_MINUTES": int(os.environ.get("SABYR_COOLDOWN_MINUTES", "15")),
    # Сколько ждём ответа доверенного лица; без ответа перевод отменяется (деньги остаются у клиента)
    "TRUSTED_WAIT_MINUTES": int(os.environ.get("SABYR_TRUSTED_WAIT_MINUTES", "30")),
    # смена и отвязка доверенного лица вступают в силу через столько часов (как у Altyn Bank — 24 ч)
    "TRUSTED_CHANGE_HOURS": int(os.environ.get("SABYR_TRUSTED_CHANGE_HOURS", "24")),
    # правило «трубку положили»: сколько минут после звонка перевод новому получателю считается связанным с ним
    "RECENT_CALL_MINUTES": int(os.environ.get("SABYR_RECENT_CALL_MINUTES", "30")),
    # сервис синтеза речи для кнопки «Прослушать» (флаг assistant_voice); пусто — озвучки нет
    "TTS_URL": os.environ.get("TTS_URL", "http://tts:8010"),
    "ASSISTANT_MIN_TURNS": 2,
    "ASSISTANT_MAX_TURNS": 4,
    "MODEL_DIR": os.environ.get("SABYR_MODEL_DIR", str(BASE_DIR.parent / "ml" / "artifacts")),
}

LEDGER_SALT = os.environ.get("LEDGER_SALT", "dev-salt")
LEDGER_GATEWAY_URL = os.environ.get("LEDGER_GATEWAY_URL", "")
LEDGER_GATEWAY_TOKEN = os.environ.get("LEDGER_GATEWAY_TOKEN", "")
LEDGER_TIMEOUT_SECONDS = float(os.environ.get("LEDGER_TIMEOUT_SECONDS", "8"))
# В тестах запись в реестр выполняется синхронно, в проде — в фоновом потоке после коммита.
LEDGER_SYNC = env_bool("LEDGER_SYNC", False)

LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "anthropic")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "")
# Один запрос к LLM: таймаут × (повторы + 1) должен быть заметно меньше таймаута мобильного клиента (20 с)
LLM_TIMEOUT_SECONDS = float(os.environ.get("LLM_TIMEOUT_SECONDS", "5"))
LLM_MAX_RETRIES = int(os.environ.get("LLM_MAX_RETRIES", "0"))
# Причины риска переформулирует LLM (с проверкой фактов); 0 — только шаблоны
LLM_REASONS = env_bool("LLM_REASONS", True)
# Сколько запросов к LLM можно сделать за сутки (0 — без ограничения). Сверх лимита — заготовленные тексты.
# Нужен на публичном адресе, чтобы посторонние не израсходовали ключ.
LLM_DAILY_LIMIT = int(os.environ.get("LLM_DAILY_LIMIT", "0"))
OWN_LLM_URL = os.environ.get("OWN_LLM_URL", "http://llm:8001/v1")
OWN_LLM_MODEL = os.environ.get("OWN_LLM_MODEL", "sabyr-assistant")

# --- Живое демо на сцене ---
# Ключ ведущего для пульта и экрана сцены; пусто — сцена выключена (эндпоинты отвечают 403).
STAGE_KEY = os.environ.get("STAGE_KEY", "")
# 1 — к LLM обращается только сессия, выбранная на пульте (она же на экране сцены); остальные вошедшие по QR
# получают шаблонные причины и заготовленные ответы помощника. Так зал не расходует лимит ключа и не занимает
# потоки backend ожиданием LLM. 0 — LLM для всех сессий.
STAGE_LLM_PINNED_ONLY = env_bool("STAGE_LLM_PINNED_ONLY", True)
# Адрес, по которому стенд открывают телефоны (его кодирует QR): https://demo.example.kz, адрес туннеля или
# http://192.168.1.10:18080 в общей сети Wi-Fi. Пусто — адрес страницы, на которой открыт экран сцены.
STAGE_PUBLIC_URL = os.environ.get("STAGE_PUBLIC_URL", "").rstrip("/")
# События пульту и телефонам идут через Redis: HTTP (gunicorn) и WebSocket (процесс ws) — разные процессы.
# Без REDIS_URL рассылки нет, телефон и пульт обновляются опросом.
ASGI_APPLICATION = "sabyr.asgi.application"
REDIS_URL = os.environ.get("REDIS_URL", "")
# D3. Лимит запросов в минуту (sabyr/ratelimit.py): по токену клиента, по тяжёлым ручкам, по адресу без токена,
# по неверному ключу ведущего. RATE_LIMIT=0 выключает; без Redis лимита нет.
RATE_LIMIT = {
    "token": int(os.environ.get("RATE_LIMIT_TOKEN", "600")),
    "heavy": int(os.environ.get("RATE_LIMIT_HEAVY", "30")),
    "address": int(os.environ.get("RATE_LIMIT_ADDRESS", "1200")),
    "bad_key": int(os.environ.get("RATE_LIMIT_BAD_KEY", "30")),
} if env_bool("RATE_LIMIT", True) else None
CHANNEL_LAYERS = {"default": {"BACKEND": "channels_redis.core.RedisChannelLayer",
                              "CONFIG": {"hosts": [REDIS_URL]}}} if REDIS_URL else {}

# Ошибки 500 пишутся в журнал контейнера с трассировкой: при DEBUG=0 Django по умолчанию отправляет их только
# администраторам по почте, и на стенде причина сбоя терялась (10.12 взаимную блокировку нашли лишь в журнале базы).
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False}},
}
