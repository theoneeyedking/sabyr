from django.urls import path

from . import consumers

websocket_urlpatterns = [
    path("ws/stage/<str:code>", consumers.StageConsumer.as_asgi()),
    path("ws/demo", consumers.SessionConsumer.as_asgi()),
]
