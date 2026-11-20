"""WebSocket: пульт и экран сцены (ws/stage/<код>?key=…) и телефон демо-сессии (ws/demo?token=…)."""
import secrets
from urllib.parse import parse_qs

from asgiref.sync import async_to_sync
from channels.generic.websocket import JsonWebsocketConsumer
from django.conf import settings

from bank.models import Client

from . import services
from .models import Stage


def _query(scope) -> dict:
    return {k: v[0] for k, v in parse_qs(scope.get("query_string", b"").decode()).items()}


class StageConsumer(JsonWebsocketConsumer):
    """Пульт и экран сцены получают полное состояние сцены при каждом изменении."""

    def connect(self):
        key = _query(self.scope).get("key", "")
        stage = Stage.objects.filter(code=self.scope["url_route"]["kwargs"]["code"]).first()
        if not settings.STAGE_KEY or not secrets.compare_digest(key.encode(), settings.STAGE_KEY.encode()) or not stage:
            self.close(code=4403)
            return
        self.group = services.stage_group(stage.id)
        async_to_sync(self.channel_layer.group_add)(self.group, self.channel_name)
        self.accept()
        self.send_json({"type": "state", "state": services.stage_state(stage)})

    def disconnect(self, code):
        if getattr(self, "group", None):
            async_to_sync(self.channel_layer.group_discard)(self.group, self.channel_name)

    def push(self, event):
        self.send_json(event["payload"])


class SessionConsumer(JsonWebsocketConsumer):
    """Телефон добровольца (или ведущего в роли доверенного лица): сигнал «звонок», «изменилось», «сессия завершена»."""

    def connect(self):
        token = _query(self.scope).get("token", "")
        client = Client.objects.filter(api_token=token).first() if token else None
        session = services.session_for_client(client) if client else None
        if session is None:
            self.close(code=4404)
            return
        self.group = services.session_group(session.id)
        async_to_sync(self.channel_layer.group_add)(self.group, self.channel_name)
        self.accept()
        self.send_json({"type": "signals", "on_call": session.on_call})

    def disconnect(self, code):
        if getattr(self, "group", None):
            async_to_sync(self.channel_layer.group_discard)(self.group, self.channel_name)

    def push(self, event):
        self.send_json(event["payload"])
