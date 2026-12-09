from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user
from orders.models import Order, OrderStatus
from orders.services import advance_status, place_order
from payments.models import CreditCard, PaymentRefund
from payments.services import checkout
from wishlist.models import Notification
from wishlist.services import set_discount

from .models import RefundStatus
from .services import decide_refund, receive_return, request_refund


def paid_order(user, cart):
    number = "4242424242424242"
    card = CreditCard.from_number(user, number, "Test Customer", 12, 2030)
    return checkout(user, cart, card, number)


def delivered_order(user, product, qty=1):
    cart = Cart.objects.create(user=user)
    add_to_cart(cart, product, qty)
    order = paid_order(user, cart)
    advance_status(order)
    advance_status(order)
    return order


class RefundTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.sales = make_user("sales_manager")
        self.product = make_product(price="1000.00", stock=5)
        self.order = delivered_order(self.user, self.product, 2)
        self.item = self.order.items.get()

    def test_request_on_delivered_order(self):
        refund = request_refund(self.user, self.item, "Not my scent")
        self.assertEqual(refund.status, RefundStatus.REQUESTED)
        self.assertEqual(refund.amount, 2000)

    def test_not_allowed_before_delivery(self):
        cart, _ = Cart.objects.get_or_create(user=self.user)
        add_to_cart(cart, self.product)
        fresh = place_order(self.user, cart)
        with self.assertRaises(ValidationError):
            request_refund(self.user, fresh.items.get())

    def test_not_allowed_after_30_days(self):
        Order.objects.filter(pk=self.order.pk).update(created_at=timezone.now() - timedelta(days=31))
        self.item.order.refresh_from_db()
        with self.assertRaises(ValidationError):
            request_refund(self.user, self.item)

    def test_allowed_on_day_30(self):
        Order.objects.filter(pk=self.order.pk).update(created_at=timezone.now() - timedelta(days=29))
        self.item.order.refresh_from_db()
        self.assertEqual(request_refund(self.user, self.item).status, RefundStatus.REQUESTED)

    def test_cannot_refund_someone_elses_order(self):
        with self.assertRaises(PermissionDenied):
            request_refund(make_user(), self.item)

    def test_cannot_request_twice(self):
        request_refund(self.user, self.item)
        with self.assertRaises(ValidationError):
            request_refund(self.user, self.item)

    def test_approval_restocks_and_emails_customer(self):
        refund = request_refund(self.user, self.item)
        receive_return(refund, self.sales)
        stock_before = self.product.__class__.objects.get(pk=self.product.pk).stock
        with self.captureOnCommitCallbacks(execute=True):
            decide_refund(refund, self.sales, approve=True)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, stock_before + 2)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(self.user.email, mail.outbox[0].to)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.REFUNDED)

    def test_rejection_keeps_stock(self):
        refund = request_refund(self.user, self.item)
        stock_before = self.product.__class__.objects.get(pk=self.product.pk).stock
        decide_refund(refund, self.sales, approve=False)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, stock_before)
        self.assertEqual(len(mail.outbox), 0)

    def test_only_sales_manager_decides(self):
        refund = request_refund(self.user, self.item)
        with self.assertRaises(PermissionDenied):
            decide_refund(refund, make_user("product_manager"), approve=True)

    def test_cannot_decide_twice(self):
        refund = request_refund(self.user, self.item)
        receive_return(refund, self.sales)
        decide_refund(refund, self.sales, approve=True)
        with self.assertRaises(ValidationError):
            decide_refund(refund, self.sales, approve=True)


class DiscountedRefundTests(TestCase):
    def test_refund_uses_price_paid_even_after_campaign_ends(self):
        user, sales = make_user(), make_user("sales_manager")
        product = make_product(price="1000.00")
        set_discount(sales, [product], 30)  # campaign running
        order = delivered_order(user, product)
        set_discount(sales, [product], 0)  # campaign over, price back to 1000
        refund = request_refund(user, order.items.get())
        self.assertEqual(refund.amount, 700)


class RefundPaymentTests(APITestCase):
    def setUp(self):
        self.customer, self.manager = make_user(), make_user("sales_manager")
        self.product = make_product(stock=5)
        self.order = delivered_order(self.customer, self.product, 2)
        self.refund = request_refund(self.customer, self.order.items.get())
        receive_return(self.refund, self.manager)
        self.client.force_authenticate(self.manager)
        self.url = f"/api/sales/refunds/{self.refund.pk}/decision/"

    def assert_pending_without_payment(self):
        self.refund.refresh_from_db()
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(self.refund.status, RefundStatus.REQUESTED)
        self.assertIsNone(self.refund.decided_at)
        self.assertIsNone(self.refund.decided_by)
        self.assertEqual(self.order.status, OrderStatus.DELIVERED)
        self.assertEqual(self.product.stock, 3)
        self.assertEqual(self.product.popularity, 2)
        self.assertFalse(PaymentRefund.objects.filter(refund_request=self.refund).exists())
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(Notification.objects.exists())

    def test_bank_receives_original_payment_and_frozen_amount(self):
        from payments import bank
        with patch("payments.services.bank.refund", wraps=bank.refund) as mocked:
            response = self.client.post(self.url, {"approve": True, "amount": "1.00"}, format="json")
        self.assertEqual(response.status_code, 200)
        mocked.assert_called_once_with(
            self.order.payment.transaction_id, self.refund.amount,
            idempotency_key=f"refund-request-{self.refund.pk}",
        )
        record = PaymentRefund.objects.get(refund_request=self.refund)
        self.assertEqual(record.payment, self.order.payment)
        self.assertEqual(record.amount, 2000)
        self.assertEqual(response.data["paymentRefund"]["transactionId"], record.transaction_id)
        self.client.force_authenticate(self.customer)
        item = self.client.get(f"/api/orders/{self.order.pk}/").data["items"][0]
        self.assertEqual(item["refund"]["paymentRefund"]["amount"], "2000.00")

    def test_bank_failure_rolls_back_and_can_be_retried(self):
        from payments.bank import RefundDeclined
        with patch("payments.services.bank.refund", side_effect=RefundDeclined("Bank unavailable")):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(self.url, {"approve": True}, format="json")
        self.assertEqual(response.status_code, 502)
        self.assert_pending_without_payment()
        response = self.client.post(self.url, {"approve": True}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(PaymentRefund.objects.count(), 1)

    def test_repeated_approval_does_not_call_bank_or_restock_twice(self):
        from payments import bank
        with patch("payments.services.bank.refund", wraps=bank.refund) as mocked:
            self.assertEqual(self.client.post(self.url, {"approve": True}, format="json").status_code, 200)
            self.assertEqual(self.client.post(self.url, {"approve": True}, format="json").status_code, 400)
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(PaymentRefund.objects.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 5)


class RefundNotificationTests(APITestCase):
    def setUp(self):
        self.customer, self.manager = make_user(), make_user("sales_manager")
        self.product = make_product(price="1000.00", stock=5)
        self.product.apply_discount(30)
        self.order = delivered_order(self.customer, self.product, 2)
        self.product.apply_discount(0)
        self.refund = request_refund(self.customer, self.order.items.get())
        receive_return(self.refund, self.manager)
        self.client.force_authenticate(self.manager)
        self.url = f"/api/sales/refunds/{self.refund.pk}/decision/"

    def test_approval_notifies_customer_with_discounted_amount_after_commit(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, {"approve": True}, format="json")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(mail.outbox), 0)
            self.assertEqual(Notification.objects.filter(user=self.customer).count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, [self.customer.email])
        for expected in ("1400.00 TL", self.product.name, f"order #{self.order.pk}",
                         "Quantity: 2", PaymentRefund.objects.get().transaction_id):
            self.assertIn(expected, email.body)
        note = Notification.objects.get(user=self.customer)
        self.assertEqual(note.product_id, self.product.pk)
        self.assertFalse(note.read)
        self.assertIn("1400.00 TL", note.message)
        self.assertIn(f"order #{self.order.pk}", note.message)
        self.assertFalse(Notification.objects.filter(user=self.manager).exists())
