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

from .models import Message
from .services import claim_conversation, close_conversation, send_message, start_conversation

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

    def test_customer_and_agent_talk_in_real_time(self):
        claim_conversation(self.conversation, self.agent)

        async def scenario():
            customer = await self.ready(self.path, jwt(self.customer))
            agent = await self.ready(self.path, jwt(self.agent))
            # "from" cannot be faked: the server decides who is writing.
            await customer.send_json_to({"type": "message", "text": " Where is my order? ", "ref": "1", "from": "agent"})
            event = await self.next_of(agent, "message")
            self.assertEqual((event["message"]["from"], event["message"]["text"]), ("customer", "Where is my order?"))
            sent = await self.next_of(customer, "sent")
            self.assertEqual((sent["ref"], sent["message"]["id"]), ("1", event["message"]["id"]))
            await agent.send_json_to({"type": "message", "text": "On its way!", "ref": "2"})
            while (event := await self.next_of(customer, "message"))["message"]["from"] != "agent":
                pass
            self.assertEqual(event["message"]["text"], "On its way!")
            await customer.disconnect()
            await agent.disconnect()

        self.run_async(scenario)
        self.assertEqual(list(Message.objects.exclude(sender_role="system").values_list("sender_role", flat=True)), ["customer", "agent"])
        self.assertEqual(set(Message.objects.exclude(sender_role="system").values_list("sender", flat=True)),
                         {self.customer.pk, self.agent.pk})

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

    def test_nobody_else_can_listen(self):
        claim_conversation(self.conversation, self.agent)
        stranger = make_user()

        async def scenario():
            await self.refused(self.path, jwt(stranger), 4404)
            await self.refused(self.path, jwt(self.other_agent), 4404)
            await self.refused(self.path, {}, 4404)
            await self.refused(self.path, {"token": "not-a-jwt"}, 4401)
            await self.refused(self.path, {"type": "message", "text": "no login"}, 4401)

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

    def test_claim_and_close_reach_the_customer_live(self):
        async def scenario():
            customer = await self.ready(self.path, jwt(self.customer))
            await database_sync_to_async(claim_conversation)(self.conversation, self.agent)
            event = await self.next_of(customer, "conversation")
            self.assertEqual(event["conversation"]["agent"]["name"], "Joey Support")
            await database_sync_to_async(close_conversation)(self.conversation, "agent")
            self.assertEqual((await self.next_of(customer, "conversation"))["conversation"]["status"], "closed")
            await customer.send_json_to({"type": "message", "text": "Wait", "ref": "9"})
            error = await self.next_of(customer, "error")
            self.assertEqual((error["ref"], error["message"]), ("9", "This chat has ended."))
            await customer.disconnect()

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

    def test_open_socket_loses_access_when_the_account_is_disabled(self):
        async def scenario():
            customer = await self.ready(self.path, jwt(self.customer))
            self.customer.is_active = False
            await database_sync_to_async(self.customer.save)()
            await database_sync_to_async(claim_conversation)(self.conversation, self.agent)
            self.assertEqual((await customer.receive_output(timeout=3))["code"], 4404)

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
