"""ASGI-приложение Sabyr. В проде обслуживает только WebSocket живого демо (отдельный процесс `ws`):
HTTP остаётся на gunicorn, чтобы долгие синхронные запросы к LLM не стояли в одной очереди."""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "sabyr.settings")
django_http = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402 — после инициализации Django

from stage.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter({
    "http": django_http,
    "websocket": URLRouter(websocket_urlpatterns),
})
