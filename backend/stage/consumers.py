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
            self.auth_message = content if isinstance(content, dict) else {}
            secret = content.get("auth") if isinstance(content, dict) else None
            if not isinstance(secret, str) or not self.authenticate(secret):
                self.close(code=4403)
            return
        if isinstance(content, dict):
            self.after_auth(content)

    def after_auth(self, content: dict):
        """Сообщения после входа; по умолчанию не ждём никаких."""

    def join(self, group: str):
        self.group = group
        async_to_sync(self.channel_layer.group_add)(group, self.channel_name)

    def disconnect(self, code):
        if self.group:
            async_to_sync(self.channel_layer.group_discard)(self.group, self.channel_name)
        if getattr(self, "mirror_group", None):
            async_to_sync(self.channel_layer.group_discard)(self.mirror_group, self.channel_name)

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
        self.stage_id = stage.id
        self.send_json({"type": "state", "state": services.stage_state(stage)})
        if self.auth_message.get("mirror") is True:
            # поток зеркала — только экрану сцены: пульту и телефону ведущего он не нужен, а весит много
            self.mirror_group = services.mirror_group(stage.id)
            async_to_sync(self.channel_layer.group_add)(self.mirror_group, self.channel_name)
            services.request_mirror_snapshot(stage.id)   # экран открыли посреди показа — телефону прислать кадр целиком
        return True

    def after_auth(self, content: dict):
        if content.get("type") == "mirror-refresh":
            services.request_mirror_snapshot(self.stage_id)


class SessionConsumer(_AuthFirst):
    """Телефон добровольца (или ведущего в роли доверенного лица): «звонок», «изменилось», «сессия завершена»."""

    def authenticate(self, token: str) -> bool:
        client = Client.objects.filter(api_token=token).first() if token else None
        session = services.session_for_client(client) if client else None
        if session is None:
            return False
        self.join(services.session_group(session.id))
        self.session_id, self.stage_id = session.id, session.stage_id
        self.mirror_client = session.client_id == client.id   # зеркало экрана — только у добровольца
        self.send_json({"type": "signals", "on_call": session.on_call})
        if self.mirror_client:
            self.send_json({"type": "mirror", "on": services.mirror_on(session.id)})
        return True

    def after_auth(self, content: dict):
        """Зеркало экрана добровольца: события rrweb уходят на экран сцены, если его сессия выбрана на пульте."""
        events = content.get("events")
        if content.get("type") != "mirror" or not self.mirror_client or not isinstance(events, list):
            return
        if len(events) > services.MIRROR_MAX_EVENTS or not services.mirror_on(self.session_id):
            return
        services.forward_mirror(self.stage_id, self.session_id, events)
