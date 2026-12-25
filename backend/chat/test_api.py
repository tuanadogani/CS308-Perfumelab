"""Live chat over HTTP (req 13, 17, 18)."""
from unittest.mock import patch

from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient, APITestCase

from accounts.models import Role
from catalog.factories import make_user
from orders.test_performance import run_in_parallel

from .models import Conversation, Message
from .services import send_message, start_conversation

URL = "/api/chat/conversations/"


def client_for(user=None, guest_token=None):
    client = APIClient()
    if user:
        client.force_authenticate(user)
    if guest_token:
        client.credentials(HTTP_X_CHAT_TOKEN=guest_token)
    return client


class ChatTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.customer = make_user(name="Ada Customer")
        cls.agent = make_user(Role.SUPPORT_AGENT, name="Joey Support")
        cls.other_agent = make_user(Role.SUPPORT_AGENT, name="Chandler Support")

    def setUp(self):
        cache.clear()  # throttle counters

    def guest_chat(self, text="Hello"):
        conversation, token = start_conversation()
        if text:
            send_message(conversation, "customer", text)
        return conversation, token

    def customer_chat(self, text="Hello"):
        conversation, _ = start_conversation(self.customer)
        send_message(conversation, "customer", text)
        return conversation

    def url(self, conversation, action=""):
        return f"{URL}{conversation.pk}/{action}"


class StartConversationTests(ChatTestCase):
    def test_guest_starts_without_login_and_gets_a_secret_token(self):
        response = client_for().post(URL)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], "waiting")
        self.assertIsNone(response.data["customer"])
        self.assertTrue(response.data["guestLabel"].startswith("Guest "))
        token = response.data["guestToken"]
        self.assertNotIn(token, str(Conversation.objects.values().get()))  # only a hash is stored
        self.assertEqual(client_for(guest_token=token).get(f"{URL}{response.data['id']}/").status_code, 200)

    def test_logged_in_customer_is_linked_and_needs_no_token(self):
        response = client_for(self.customer).post(URL, {"customer": self.agent.pk})
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("guestToken", response.data)
        self.assertEqual(Conversation.objects.get().customer, self.customer)

    def test_the_first_message_can_come_with_the_start(self):
        response = client_for().post(URL, {"text": "Hello!"}, format="json")
        self.assertEqual([m["text"] for m in response.data["messages"]], ["Hello!"])
        self.assertEqual(client_for().post(URL, {"text": "x" * 4001}, format="json").status_code, 400)
        self.assertEqual(Conversation.objects.count(), 1)  # the refused one was not created

    def test_starting_chats_is_rate_limited(self):
        with patch("chat.views.StartThrottle.get_rate", return_value="2/hour"):
            codes = [client_for().post(URL).status_code for _ in range(3)]
        self.assertEqual(codes, [201, 201, 429])

    def test_staff_cannot_start_a_customer_chat(self):
        for role in (Role.SUPPORT_AGENT, Role.SALES_MANAGER, Role.PRODUCT_MANAGER):
            self.assertEqual(client_for(make_user(role)).post(URL).status_code, 403)

    def test_a_guest_chat_never_becomes_part_of_an_account(self):
        conversation, _ = self.guest_chat()
        client = client_for(self.customer)
        self.assertEqual(client.get(self.url(conversation)).status_code, 404)
        self.assertNotEqual(client.post(URL).data["id"], str(conversation.pk))


class QueueAndClaimTests(ChatTestCase):
    def test_queue_lists_waiting_chats_oldest_first_with_a_preview(self):
        first, _ = self.guest_chat("Do you ship to Izmir?")
        second = self.customer_chat("Where is my order?")
        self.guest_chat(text=None)  # opened the window but wrote nothing
        data = client_for(self.agent).get(URL).data
        self.assertEqual([c["id"] for c in data], [str(first.pk), str(second.pk)])
        self.assertEqual(data[0]["lastMessage"]["text"], "Do you ship to Izmir?")
        self.assertEqual(data[1]["customer"], {"id": self.customer.pk, "name": "Ada Customer"})
        self.assertNotIn("messages", data[0])

    def test_queue_is_for_support_agents_only(self):
        self.assertEqual(client_for().get(URL).status_code, 401)
        for user in (self.customer, make_user(Role.SALES_MANAGER), make_user(Role.PRODUCT_MANAGER)):
            self.assertEqual(client_for(user).get(URL).status_code, 403)

    def test_queue_query_count_does_not_grow(self):
        client = client_for(self.agent)
        self.guest_chat()
        with CaptureQueriesContext(connection) as one:
            client.get(URL)
        for _ in range(5):
            self.guest_chat()
        with self.assertNumQueries(len(one)):
            self.assertEqual(len(client.get(URL).data), 6)

    def test_claim_moves_the_chat_out_of_the_other_agents_queue(self):
        conversation, _ = self.guest_chat()
        response = client_for(self.agent).post(self.url(conversation, "claim/"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "active")
        self.assertEqual(response.data["agent"], {"id": self.agent.pk, "name": "Joey Support"})
        self.assertEqual(response.data["messages"][-1]["text"], "Joey Support joined the chat")
        self.assertEqual(client_for(self.other_agent).get(URL).data, [])

    def test_claimed_chat_cannot_be_claimed_by_another_agent(self):
        conversation, _ = self.guest_chat()
        client_for(self.agent).post(self.url(conversation, "claim/"))
        response = client_for(self.other_agent).post(self.url(conversation, "claim/"))
        self.assertEqual(response.status_code, 409)
        conversation.refresh_from_db()
        self.assertEqual(conversation.assigned_agent, self.agent)

    def test_claiming_twice_is_harmless_and_customers_cannot_claim(self):
        conversation, token = self.guest_chat()
        self.assertEqual(client_for(self.customer).post(self.url(conversation, "claim/")).status_code, 403)
        self.assertEqual(client_for(guest_token=token).post(self.url(conversation, "claim/")).status_code, 401)
        for _ in range(2):
            self.assertEqual(client_for(self.agent).post(self.url(conversation, "claim/")).status_code, 200)
        self.assertEqual(Message.objects.filter(sender_role="system").count(), 1)


class ChatConcurrencyTests(TransactionTestCase):
    """Real threads and database connections (req 18)."""

    def test_only_one_of_many_agents_wins_a_claim(self):
        conversation, _ = start_conversation()
        agents = [make_user(Role.SUPPORT_AGENT) for _ in range(6)]
        jobs = [lambda a=a: client_for(a).post(f"{URL}{conversation.pk}/claim/").status_code for a in agents]
        self.assertEqual(sorted(run_in_parallel(jobs)), [200] + [409] * 5)
        self.assertEqual(Message.objects.filter(sender_role="system").count(), 1)

    def test_double_click_starts_one_chat(self):
        cache.clear()
        customer = make_user()
        jobs = [lambda: client_for(customer).post(URL).data["id"] for _ in range(5)]
        self.assertEqual(len(set(run_in_parallel(jobs))), 1)
        self.assertEqual(Conversation.objects.count(), 1)
