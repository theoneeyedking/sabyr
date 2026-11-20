"""WebSocket: пульт и экран сцены (ws/stage/<код>) и телефон демо-сессии (ws/demo).

Ключ ведущего и токен клиента приходят первым сообщением {"auth": "…"}, а не в адресе:
адрес подключения попадает в журналы прокси и сервера, секреты там оказаться не должны.
"""
import secrets

from asgiref.sync import async_to_sync
from channels.generic.websocket import JsonWebsocketConsumer
from django.conf import settings

from bank.models import Client

from . import services
from .models import Stage


class _AuthFirst(JsonWebsocketConsumer):
    group = None

    def connect(self):
        self.accept()

    def receive_json(self, content, **kwargs):
        if self.group is None:
            secret = content.get("auth") if isinstance(content, dict) else None
            if not isinstance(secret, str) or not self.authenticate(secret):
                self.close(code=4403)
            return
        # после входа от клиента ничего не ждём

    def join(self, group: str):
        self.group = group
        async_to_sync(self.channel_layer.group_add)(group, self.channel_name)

    def disconnect(self, code):
        if self.group:
            async_to_sync(self.channel_layer.group_discard)(self.group, self.channel_name)

    def push(self, event):
        self.send_json(event["payload"])


class StageConsumer(_AuthFirst):
    """Пульт и экран сцены получают полное состояние сцены при каждом изменении."""

    def authenticate(self, key: str) -> bool:
        if not settings.STAGE_KEY or not secrets.compare_digest(key.encode(), settings.STAGE_KEY.encode()):
            return False
        stage = Stage.objects.filter(code=self.scope["url_route"]["kwargs"]["code"]).first()
        if stage is None:
            return False
        self.join(services.stage_group(stage.id))
        self.send_json({"type": "state", "state": services.stage_state(stage)})
        return True


class SessionConsumer(_AuthFirst):
    """Телефон добровольца (или ведущего в роли доверенного лица): «звонок», «изменилось», «сессия завершена»."""

    def authenticate(self, token: str) -> bool:
        client = Client.objects.filter(api_token=token).first() if token else None
        session = services.session_for_client(client) if client else None
        if session is None:
            return False
        self.join(services.session_group(session.id))
        self.send_json({"type": "signals", "on_call": session.on_call})
        return True
