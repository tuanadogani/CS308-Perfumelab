"""Live chat over WebSocket (req 13, 17): login, real-time delivery, and who may listen.

TransactionTestCase, because events are pushed when a transaction really commits.
"""
from unittest.mock import patch

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.test import TransactionTestCase
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import Role
from catalog.factories import make_user
from config.asgi import application

from .services import send_message, start_conversation

ORIGIN = [(b"origin", b"http://localhost:5173")]


def jwt(user):
    return {"token": str(AccessToken.for_user(user))}


async def open_socket(path, login):
    """Connect and log in. Returns (socket, first answer)."""
    socket = WebsocketCommunicator(application, path, headers=ORIGIN)
    connected, _ = await socket.connect()
    assert connected
    await socket.send_json_to({"type": "auth", **login})
    return socket, await socket.receive_output(timeout=3)


class WebSocketTests(TransactionTestCase):
    def setUp(self):
        self.customer = make_user(name="Ada Customer")
        self.agent = make_user(Role.SUPPORT_AGENT, name="Joey Support")
        self.other_agent = make_user(Role.SUPPORT_AGENT)
        self.conversation, _ = start_conversation(self.customer)
        self.path = f"/ws/chat/conversations/{self.conversation.pk}/"

    def run_async(self, scenario):
        async_to_sync(scenario)()

    async def ready(self, path, login):
        socket, answer = await open_socket(path, login)
        self.assertEqual(answer.get("text"), '{"type": "ready"}', answer)
        return socket

    async def refused(self, path, login, code):
        _, answer = await open_socket(path, login)
        self.assertEqual((answer["type"], answer.get("code")), ("websocket.close", code))

    async def next_of(self, socket, kind):
        while True:
            event = await socket.receive_json_from(timeout=3)
            if event["type"] == kind:
                return event

    def test_guest_connects_with_the_secret_token(self):
        conversation, token = start_conversation()
        path = f"/ws/chat/conversations/{conversation.pk}/"

        async def scenario():
            guest = await self.ready(path, {"guestToken": token})
            await guest.send_json_to({"type": "message", "text": "Hi", "ref": "1"})
            self.assertEqual((await self.next_of(guest, "sent"))["message"]["from"], "customer")
            await guest.disconnect()
            await self.refused(path, {"guestToken": "guess"}, 4404)

        self.run_async(scenario)

    def test_a_silent_connection_is_closed(self):
        async def scenario():
            with patch("chat.consumers.AUTH_TIMEOUT_SECONDS", 0.05):
                socket = WebsocketCommunicator(application, self.path, headers=ORIGIN)
                await socket.connect()
                self.assertEqual((await socket.receive_output(timeout=3))["code"], 4401)

        self.run_async(scenario)

    def test_other_websites_cannot_connect(self):
        async def scenario():
            socket = WebsocketCommunicator(application, self.path, headers=[(b"origin", b"http://evil.example")])
            connected, _ = await socket.connect()
            self.assertFalse(connected)

        self.run_async(scenario)

    def test_bad_messages_get_an_error_and_keep_the_connection(self):
        async def scenario():
            socket = await self.ready(self.path, jwt(self.customer))
            for bad in ("not json", "[1]", '{"type": "message"}', '{"type": "message", "text": "  "}', "x" * 40000):
                await socket.send_to(text_data=bad)
                await self.next_of(socket, "error")
            await socket.send_json_to({"type": "message", "text": "Still here", "ref": "1"})
            await self.next_of(socket, "sent")
            await socket.disconnect()

        self.run_async(scenario)

    def test_queue_socket_is_for_agents_and_carries_no_chat_content(self):
        async def scenario():
            await self.refused("/ws/chat/queue/", jwt(self.customer), 4404)
            await self.refused("/ws/chat/queue/", {}, 4404)
            agent = await self.ready("/ws/chat/queue/", jwt(self.agent))
            await database_sync_to_async(send_message)(self.conversation, "customer", "Secret text")
            self.assertEqual(await agent.receive_json_from(timeout=3), {"type": "queue"})
            await agent.disconnect()

        self.run_async(scenario)
