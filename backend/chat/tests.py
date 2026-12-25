import hashlib

from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import Role, User

from .models import Attachment, Conversation, Message


class ChatTests(APITestCase):
    url = "/api/chat/conversations/"

    def authenticate(self, role):
        user = User.objects.create_user(email="test@example.com", role=role)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")
        return user

    def test_guest(self):
        response = self.client.post(self.url, {"guestLabel": " Mia ", "customer": 12}, format="json")
        self.assertEqual(response.status_code, 201)
        data = response.json()
        chat = Conversation.objects.get(pk=data["id"])
        self.assertIsNone(chat.customer_id)
        self.assertIsNone(chat.assigned_agent_id)
        self.assertEqual(chat.guest_label, "Mia")
        self.assertEqual(chat.status, "waiting")
        self.assertEqual(chat.guest_token_hash, hashlib.sha256(data["guestToken"].encode()).hexdigest())
        self.assertNotIn(chat.guest_token_hash, response.content.decode())
        other = self.client.post(self.url).json()
        self.assertTrue(other["guestLabel"])
        self.assertNotEqual(data["guestToken"], other["guestToken"])

    def test_customer_identity_comes_from_jwt(self):
        user = self.authenticate(Role.CUSTOMER)
        response = self.client.post(self.url, {"customer": 999, "guestLabel": "Guest", "status": "active"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["customer"]["id"], user.pk)
        self.assertNotIn("guestToken", response.json())
        chat = Conversation.objects.get(customer=user)
        self.assertEqual(chat.status, "waiting")
        self.assertFalse(chat.guest_token_hash)

    def test_invalid_inputs_do_not_create_chats(self):
        self.assertEqual(self.client.post(self.url, {"guestLabel": "x" * 81}).status_code, 400)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer invalid")
        self.assertEqual(self.client.post(self.url).status_code, 401)
        self.authenticate(Role.SUPPORT_AGENT)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertFalse(Conversation.objects.exists())

    def test_owner_constraint_and_history(self):
        user = self.authenticate(Role.CUSTOMER)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Conversation.objects.create()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Conversation.objects.create(customer=user, guest_token_hash="x" * 64)
        chat = Conversation.objects.create(customer=user)
        msg = chat.messages.create(sender=user, sender_role=Message.Sender.CUSTOMER)
        Attachment.objects.create(message=msg, file="chat/a.pdf", name="a.pdf",
                                  content_type="application/pdf", size=120)
        self.assertEqual(chat.messages.get().attachment.name, "a.pdf")
        chat.delete()
        self.assertFalse(Message.objects.exists())
        self.assertFalse(Attachment.objects.exists())
