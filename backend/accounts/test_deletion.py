"""Deleting accounts: no errors, no personal data left, no lost shop records."""
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.deletion import ANONYMIZED, DELETED, delete_account
from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user
from chat.models import Attachment, Conversation
from chat.services import claim_conversation, send_message, start_conversation
from orders.invoices import render_invoice_pdf
from orders.models import Invoice, Order
from orders.services import advance_status
from payments.models import CreditCard, Payment
from payments.services import checkout
from refunds.models import RefundRequest
from refunds.services import decide_refund, receive_return, request_refund
from reviews.models import Comment, Rating
from reviews.services import submit_comment, submit_rating
from wishlist.models import Notification, WishlistItem

User = get_user_model()
NUMBER = "4242424242424242"


class DeleteAccountTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        settings = override_settings(MEDIA_ROOT=self.folder)
        settings.enable()
        self.addCleanup(settings.disable)
        self.customer = make_user(name="Ada Customer", tax_id="12345678901")
        self.product = make_product(price="100.00", stock=50)

    def buy(self, user=None):
        user = user or self.customer
        cart, _ = Cart.objects.get_or_create(user=user)
        add_to_cart(cart, self.product, 1)
        card = CreditCard.from_number(user, NUMBER, "Ada", 12, 2030)
        return checkout(user, cart, card, NUMBER, shipping_address="Istanbul")

    def use_everything(self):
        """One delivered + refunded order, one cancelled, one open, and data in every app."""
        delivered = self.buy()
        advance_status(delivered)
        advance_status(delivered)
        submit_rating(self.customer, self.product, 5)
        submit_comment(self.customer, self.product, "Lovely")
        manager = make_user("sales_manager")
        refund = request_refund(self.customer, delivered.items.get())
        receive_return(refund, manager)
        decide_refund(refund, manager, True)
        cancelled = self.buy()
        client = APIClient()
        client.force_authenticate(self.customer)
        self.assertEqual(client.post(f"/api/orders/{cancelled.pk}/cancel/").status_code, 200)
        self.buy()
        add_to_cart(Cart.objects.get(user=self.customer), self.product, 1)
        WishlistItem.objects.create(user=self.customer, product=self.product)
        Notification.objects.create(user=self.customer, message="Hi")
        self.chat_with_file()

    def chat_with_file(self):
        chat, _ = start_conversation(self.customer)
        send_message(chat, "customer", "See this", SimpleUploadedFile("id.pdf", b"%PDF-1.7"), user=self.customer)
        return chat

    def files(self):
        return [f for f in self.folder.rglob("*") if f.is_file()]

    def assert_no_personal_data(self):
        for model in (Rating, Comment, Cart, WishlistItem, Notification, CreditCard):
            self.assertFalse(model.objects.filter(user=self.customer.pk).exists(), model)
        self.assertFalse(Conversation.objects.exists())
        self.assertFalse(Attachment.objects.exists())
        self.assertEqual(self.files(), [])

    def test_account_without_orders_is_removed_completely(self):
        self.chat_with_file()
        self.assertEqual(len(self.files()), 1)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(delete_account(self.customer), DELETED)
        self.assertFalse(User.objects.filter(pk=self.customer.pk).exists())
        self.assert_no_personal_data()

    def test_account_with_orders_loses_its_personal_data_but_keeps_the_records(self):
        self.use_everything()
        with self.assertRaises(ProtectedError):
            self.customer.delete()  # why delete_account exists
        totals = list(Order.objects.order_by("pk").values_list("pk", "total", "status"))
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(delete_account(self.customer), ANONYMIZED)
        self.assert_no_personal_data()
        user = User.objects.get(pk=self.customer.pk)
        self.assertEqual((user.name, user.tax_id, user.home_address, user.is_active), ("Deleted user", "", "", False))
        self.assertNotIn("example.com", user.email)
        self.assertEqual(list(Order.objects.order_by("pk").values_list("pk", "total", "status")), totals)
        self.assertEqual((Invoice.objects.count(), Payment.objects.count()), (3, 3))
        self.assertTrue(render_invoice_pdf(Invoice.objects.first()).startswith(b"%PDF"))

    def test_managers_can_still_open_their_lists(self):
        self.use_everything()
        delete_account(self.customer)
        for role, url in (("product_manager", "/api/product-manager/deliveries/"), ("product_manager", "/api/product-manager/comments/"),
                          ("sales_manager", "/api/sales/refunds/")):
            client = APIClient()
            client.force_authenticate(make_user(role))
            self.assertEqual(client.get(url).status_code, 200, url)

    def test_purge_removes_the_orders_too_and_nobody_elses(self):
        self.use_everything()
        theirs = self.buy(make_user())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(delete_account(self.customer, purge=True), DELETED)
        self.assertFalse(User.objects.filter(pk=self.customer.pk).exists())
        self.assertFalse(RefundRequest.objects.exists())
        self.assertEqual(list(Order.objects.all()), [theirs])
        self.assert_no_personal_data()

    def test_old_sessions_and_password_stop_working_and_the_email_is_free_again(self):
        self.buy()
        email, refresh = self.customer.email, RefreshToken.for_user(self.customer)
        delete_account(self.customer)
        client = APIClient()
        login = client.post("/api/auth/login/", {"email": email, "password": "TestPassword!2026"}, format="json")
        self.assertEqual(login.status_code, 401)
        self.assertEqual(client.post("/api/auth/refresh/", {"refresh": str(refresh)}, format="json").status_code, 401)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")
        self.assertEqual(client.get("/api/auth/me/").status_code, 401)
        User.objects.create_user(email, "TestPassword!2026")

    def test_deleted_agents_open_chats_return_to_the_queue(self):
        agent, next_agent = make_user("support_agent"), make_user("support_agent")
        chat, _ = start_conversation(self.customer, "Hello")
        claim_conversation(chat, agent)
        send_message(chat, "agent", "Hi!", user=agent)
        self.assertEqual(delete_account(agent), DELETED)
        chat.refresh_from_db()
        self.assertEqual((chat.status, chat.assigned_agent), ("waiting", None))
        self.assertTrue(chat.messages.filter(text="Hi!").exists())
        self.assertEqual(claim_conversation(chat, next_agent).assigned_agent, next_agent)

    def test_an_error_leaves_everything_untouched(self):
        self.use_everything()
        with patch.object(User, "save", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            with self.captureOnCommitCallbacks(execute=True):
                delete_account(self.customer)
        self.assertTrue(Comment.objects.filter(user=self.customer).exists())
        self.assertEqual(len(self.files()), 1)

    def test_reset_demo_customer_works_after_a_cancelled_order(self):
        self.use_everything()
        call_command("reset_demo_customer", email=self.customer.email, stdout=StringIO())
        self.assertFalse(Order.objects.filter(user=self.customer).exists())


class DeleteUserCommandTests(TestCase):
    def run_command(self, *args):
        out = StringIO()
        call_command("delete_user", *args, stdout=out)
        return out.getvalue()

    def test_deletes_only_after_yes(self):
        user = make_user()
        with patch("builtins.input", return_value="no"), self.assertRaises(CommandError):
            self.run_command(user.email)
        self.assertTrue(User.objects.filter(pk=user.pk).exists())
        with patch("builtins.input", return_value="yes"):
            self.assertIn("Deleted", self.run_command(user.email))
        self.assertFalse(User.objects.filter(pk=user.pk).exists())

    def test_yes_flag_and_unknown_email(self):
        user = make_user()
        self.run_command(user.email.upper(), "--yes")
        self.assertFalse(User.objects.filter(pk=user.pk).exists())
        with self.assertRaises(CommandError):
            self.run_command("nobody@example.com", "--yes")
