"""Live chat over HTTP (req 13, 17, 18): start, queue, claim, attachments, close, permissions."""
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient, APITestCase

from accounts.models import Role
from catalog.factories import make_product, make_user
from orders.test_performance import run_in_parallel
from wishlist.models import WishlistItem

from . import attachments
from .attachments import detect_type
from .models import Attachment, Conversation, Message
from .services import claim_conversation, send_message, start_conversation

URL = "/api/chat/conversations/"
PDF = b"%PDF-1.7 invoice"
PNG = b"\x89PNG\r\n\x1a\n picture"
MP4 = b"\x00\x00\x00\x18ftypisom video"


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
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        settings = override_settings(MEDIA_ROOT=self.folder)
        settings.enable()
        self.addCleanup(settings.disable)

    def saved_files(self):
        return [f for f in self.folder.rglob("*") if f.is_file()]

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

    def test_customer_with_an_open_chat_gets_the_same_one(self):
        client = client_for(self.customer)
        first = client.post(URL).data["id"]
        self.assertEqual(client.post(URL).data["id"], first)
        client.post(f"{URL}{first}/close/")
        self.assertNotEqual(client.post(URL).data["id"], first)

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


class PermissionTests(ChatTestCase):
    def test_only_the_owner_and_the_claimed_agent_can_open_a_chat(self):
        conversation = self.customer_chat()
        for client in (client_for(), client_for(guest_token="guess"), client_for(make_user()), client_for(self.agent)):
            for method, action in (("get", ""), ("post", "close/"), ("post", "attachments/")):
                self.assertEqual(getattr(client, method)(self.url(conversation, action)).status_code, 404)
        claim_conversation(conversation, self.agent)
        self.assertEqual(client_for(self.customer).get(self.url(conversation)).status_code, 200)
        self.assertEqual(client_for(self.agent).get(self.url(conversation)).status_code, 200)
        self.assertEqual(client_for(self.other_agent).get(self.url(conversation)).status_code, 404)

    def test_context_is_shown_to_the_claimed_agent_only(self):
        product = make_product(name="Oud Royale")
        WishlistItem.objects.create(user=self.customer, product=product)
        conversation = self.customer_chat()
        url = self.url(conversation, "context/")
        self.assertEqual(client_for(self.agent).get(url).status_code, 404)
        claim_conversation(conversation, self.agent)
        data = client_for(self.agent).get(url).data
        self.assertEqual(data["customer"]["email"], self.customer.email)
        self.assertEqual(data["wishlist"][0]["name"], "Oud Royale")
        self.assertEqual(client_for(self.other_agent).get(url).status_code, 404)
        self.assertEqual(client_for(self.customer).get(url).status_code, 403)

    def test_guest_context_is_empty(self):
        conversation, _ = self.guest_chat()
        claim_conversation(conversation, self.agent)
        data = client_for(self.agent).get(self.url(conversation, "context/")).data
        self.assertTrue(data["isGuest"])
        self.assertIsNone(data["customer"])


class CloseTests(ChatTestCase):
    def test_agent_closes_and_the_history_stays_readable(self):
        conversation, token = self.guest_chat("Thanks!")
        claim_conversation(conversation, self.agent)
        self.assertEqual(client_for(self.agent).post(self.url(conversation, "close/")).data["status"], "closed")
        texts = [m["text"] for m in client_for(guest_token=token).get(self.url(conversation)).data["messages"]]
        self.assertEqual(texts, ["Thanks!", "Joey Support joined the chat", "The advisor ended the chat"])
        self.assertEqual(client_for(self.agent).get(URL).data[0]["status"], "closed")

    def test_closed_chat_takes_no_messages_or_claims(self):
        conversation, token = self.guest_chat()
        client = client_for(guest_token=token)
        for _ in range(2):  # closing twice is harmless
            self.assertEqual(client.post(self.url(conversation, "close/")).status_code, 200)
        upload = {"file": SimpleUploadedFile("a.pdf", PDF)}
        self.assertEqual(client.post(self.url(conversation, "attachments/"), upload).status_code, 400)
        self.assertEqual(client_for(self.agent).post(self.url(conversation, "claim/")).status_code, 400)
        self.assertEqual(self.saved_files(), [])


class AttachmentTests(ChatTestCase):
    def upload(self, client, conversation, name, content, **extra):
        return client.post(self.url(conversation, "attachments/"), {"file": SimpleUploadedFile(name, content), **extra})

    def test_pdf_image_and_video_are_accepted(self):
        conversation, token = self.guest_chat()
        client = client_for(guest_token=token)
        for name, content, kind in (("a.pdf", PDF, "application/pdf"), ("b.png", PNG, "image/png"), ("c.mp4", MP4, "video/mp4")):
            response = self.upload(client, conversation, name, content, text="See this")
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.data["text"], "See this")
            self.assertEqual(response.data["attachment"]["name"], name)
            self.assertEqual(response.data["attachment"]["type"], kind)

    def test_type_comes_from_the_content_not_from_the_name(self):
        conversation, token = self.guest_chat()
        fake = SimpleUploadedFile("invoice.pdf", b"MZ program", content_type="application/pdf")
        response = client_for(guest_token=token).post(self.url(conversation, "attachments/"), {"file": fake})
        self.assertEqual(response.status_code, 400)
        self.assertIn("Only PDF", response.data["message"])
        self.assertFalse(Attachment.objects.exists())
        self.assertEqual(conversation.messages.count(), 1)

    def test_size_limit(self):
        conversation, token = self.guest_chat()
        with patch.object(attachments, "MAX_ATTACHMENT_BYTES", 20):
            self.assertEqual(self.upload(client_for(guest_token=token), conversation, "a.pdf", PDF + b"x" * 20).status_code, 400)
        with patch("chat.views.MAX_ATTACHMENT_BYTES", -64 * 1024):
            self.assertEqual(self.upload(client_for(guest_token=token), conversation, "a.pdf", PDF).status_code, 413)
        self.assertEqual(self.saved_files(), [])

    def test_a_missing_or_empty_file_is_refused(self):
        conversation, token = self.guest_chat()
        client = client_for(guest_token=token)
        self.assertEqual(client.post(self.url(conversation, "attachments/"), {"text": "no file"}).status_code, 400)
        self.assertEqual(self.upload(client, conversation, "a.pdf", b"").status_code, 400)

    def test_download_is_private_and_never_uses_the_name_on_disk(self):
        conversation, token = self.guest_chat()
        attachment = self.upload(client_for(guest_token=token), conversation, "../../evil.pdf", PDF).data["attachment"]
        self.assertEqual(attachment["name"], "evil.pdf")
        self.assertNotIn("evil", str(self.saved_files()))
        url = self.url(conversation, f"attachments/{attachment['id']}/")
        response = client_for(guest_token=token).get(url)
        self.assertEqual(b"".join(response.streaming_content), PDF)
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(client_for().get(url).status_code, 404)
        self.assertEqual(client_for(self.agent).get(url).status_code, 404)
        claim_conversation(conversation, self.agent)
        self.assertEqual(b"".join(client_for(self.agent).get(url).streaming_content), PDF)

    def test_an_attachment_cannot_be_read_through_another_chat(self):
        conversation, token = self.guest_chat()
        attachment = self.upload(client_for(guest_token=token), conversation, "a.pdf", PDF).data["attachment"]
        other, other_token = self.guest_chat()
        url = self.url(other, f"attachments/{attachment['id']}/")
        self.assertEqual(client_for(guest_token=other_token).get(url).status_code, 404)


class DetectTypeTests(SimpleTestCase):
    def test_other_formats_are_refused(self):
        for content in (b"<svg onload=alert(1)>", b"<html>", b"PK\x03\x04zip", b"", b"\x00\x00\x00\x18ftypheic", b"RIFF1234WAVE"):
            self.assertIsNone(detect_type(content))

    def test_allowed_formats(self):
        self.assertEqual(detect_type(b"\xff\xd8\xff\xe0"), "image/jpeg")
        self.assertEqual(detect_type(b"GIF89a"), "image/gif")
        self.assertEqual(detect_type(b"RIFF1234WEBP"), "image/webp")
        self.assertEqual(detect_type(b"\x00\x00\x00\x14ftypqt  "), "video/quicktime")
        self.assertEqual(detect_type(b"\x1a\x45\xdf\xa3...webm"), "video/webm")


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
