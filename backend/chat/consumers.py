"""WebSocket side of the live chat (req 13).

/ws/chat/conversations/<id>/  the customer (or guest) and the agent who claimed the chat
/ws/chat/queue/               every support agent: "the queue changed, reload it"

Browsers cannot add an Authorization header to a WebSocket, and a token in the URL would end up
in server logs, so the first message must be the login:
  client -> {"type": "auth", "token": "<JWT>"}  or  {"type": "auth", "guestToken": "..."}
  server -> {"type": "ready"}
Then, on a conversation:
  client -> {"type": "message", "text": "Hi", "ref": "1"}
  server -> {"type": "sent", "ref": "1", "message": {...}}   to the sender
            {"type": "error", "ref": "1", "message": "..."}  when it was refused
            {"type": "message", "message": {...}}            to both sides
            {"type": "conversation", "conversation": {...}}  claimed or closed
"""
import asyncio
import json

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken

from accounts.models import Role

from .access import find_conversation
from .events import AGENTS_GROUP, conversation_group
from .models import Conversation
from .payloads import message_payload
from .services import send_message

AUTH_TIMEOUT_SECONDS = 10
MAX_FRAME_LENGTH = 32 * 1024

# Close codes, also used in frontend/src/api/chatSocket.js
CLOSE_BAD_LOGIN = 4401   # missing or expired token: log in again and reconnect
CLOSE_NO_ACCESS = 4404   # not your conversation: do not retry


class NoAccess(Exception):
    pass


class ChatSocket(AsyncWebsocketConsumer):
    """Shared part: login with the first message, then join `self.group`."""

    group = None
    ready = False
    user_id = None
    guest_token = ""
    timeout = None

    async def connect(self):
        await self.accept()
        self.timeout = asyncio.create_task(self.close_without_login())

    async def close_without_login(self):
        await asyncio.sleep(AUTH_TIMEOUT_SECONDS)
        await self.close(code=CLOSE_BAD_LOGIN)

    async def disconnect(self, code):
        if self.timeout:
            self.timeout.cancel()
        if self.ready:
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def send_json(self, content):
        await self.send(text_data=json.dumps(content))

    async def receive(self, text_data=None, bytes_data=None):
        try:
            if text_data is None or len(text_data) > MAX_FRAME_LENGTH:
                raise ValueError
            content = json.loads(text_data)
            if not isinstance(content, dict):
                raise ValueError
        except ValueError:
            await self.send_json({"type": "error", "message": "Invalid message."})
            return
        try:
            if self.ready:
                await self.handle(content)
            else:
                await self.login(content)
        except (AuthenticationFailed, InvalidToken):
            await self.close(code=CLOSE_BAD_LOGIN)
        except NoAccess:
            await self.close(code=CLOSE_NO_ACCESS)

    async def login(self, content):
        token, guest_token = content.get("token") or "", content.get("guestToken") or ""
        if content.get("type") != "auth" or not isinstance(token, str) or not isinstance(guest_token, str):
            raise InvalidToken
        if token:
            self.user_id = await self.user_id_from(token)
        self.guest_token = guest_token
        await self.check_access()
        self.timeout.cancel()
        await self.channel_layer.group_add(self.group, self.channel_name)
        self.ready = True
        await self.send_json({"type": "ready"})

    @database_sync_to_async
    def user_id_from(self, token):
        auth = JWTAuthentication()
        return auth.get_user(auth.get_validated_token(token)).pk

    def load_user(self):
        """Fresh from the database, so a disabled account or changed role counts at once."""
        return get_user_model().objects.filter(pk=self.user_id, is_active=True).first() if self.user_id else None

    async def chat_event(self, message):
        """An event from events.py. Access is checked again because the socket may be hours old."""
        try:
            await self.check_access()
        except NoAccess:
            await self.close(code=CLOSE_NO_ACCESS)
            return
        await self.send_json(message["event"])

    async def check_access(self):
        raise NotImplementedError

    async def handle(self, content):
        """Messages after login; the queue socket only listens."""


class ConversationConsumer(ChatSocket):
    @property
    def group(self):
        return conversation_group(self.scope["url_route"]["kwargs"]["pk"])

    def find(self, user):
        try:
            return find_conversation(self.scope["url_route"]["kwargs"]["pk"], user, self.guest_token)
        except Conversation.DoesNotExist:
            raise NoAccess

    @database_sync_to_async
    def check_access(self):
        self.find(self.load_user())

    async def handle(self, content):
        ref = content.get("ref")
        if content.get("type") != "message" or not isinstance(content.get("text"), str):
            await self.send_json({"type": "error", "ref": ref, "message": "Invalid message."})
            return
        try:
            message = await self.save_message(content["text"])
        except ValidationError as exc:
            await self.send_json({"type": "error", "ref": ref, "message": " ".join(exc.messages)})
            return
        await self.send_json({"type": "sent", "ref": ref, "message": message})

    @database_sync_to_async
    def save_message(self, text):
        user = self.load_user()
        conversation, side = self.find(user)  # the side comes from the login, never from the client
        return message_payload(send_message(conversation, side, text, user=user))


class QueueConsumer(ChatSocket):
    group = AGENTS_GROUP

    @database_sync_to_async
    def check_access(self):
        user = self.load_user()
        if user is None or user.role != Role.SUPPORT_AGENT:
            raise NoAccess
