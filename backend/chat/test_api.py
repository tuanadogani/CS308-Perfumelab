"""Live chat over HTTP (req 13, 17, 18)."""
from unittest.mock import patch

from django.core.cache import cache
from django.test import TransactionTestCase
from rest_framework.test import APIClient, APITestCase

from accounts.models import Role
from catalog.factories import make_user
from orders.test_performance import run_in_parallel

from .models import Conversation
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


class ChatConcurrencyTests(TransactionTestCase):
    """Real threads and database connections (req 18)."""

    def test_double_click_starts_one_chat(self):
        cache.clear()
        customer = make_user()
        jobs = [lambda: client_for(customer).post(URL).data["id"] for _ in range(5)]
        self.assertEqual(len(set(run_in_parallel(jobs))), 1)
        self.assertEqual(Conversation.objects.count(), 1)
