"""Cancelling a paid order refunds the payment (req 14, bug: cancellations kept the money)."""
from unittest import mock

from django.core import mail
from django.urls import reverse
from rest_framework.test import APITestCase

from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user
from orders.models import Order, OrderStatus
from orders.services import advance_status, place_order
from wishlist.models import Notification

from .bank import RefundDeclined
from .models import CancellationRefund, Payment

CARD = {"cardNumber": "4242424242424242", "holderName": "Buyer", "expiryMonth": 12,
        "expiryYear": 2030, "cvv": "123"}


class CancellationRefundTests(APITestCase):
    def setUp(self):
        self.user = make_user()
        self.product = make_product(price="2500.00", stock=5)
        add_to_cart(Cart.objects.create(user=self.user), self.product, 2)
        self.client.force_authenticate(self.user)
        response = self.client.post(reverse("checkout"), CARD, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.order = Order.objects.get(pk=response.data["order"]["id"])
        mail.outbox.clear()

    def cancel(self):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("customer-order-cancel", args=[self.order.pk]))

    def test_cancel_refunds_the_full_payment(self):
        response = self.cancel()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], OrderStatus.CANCELLED)
        refund = CancellationRefund.objects.get(payment__order=self.order)
        self.assertEqual(refund.amount, Payment.objects.get(order=self.order).amount)
        self.assertEqual(refund.amount, 5000)
        self.assertTrue(refund.transaction_id.startswith("RFND-"))

    def test_response_shows_the_refund(self):
        data = self.cancel().data["cancellationRefund"]
        self.assertEqual(data["amount"], "5000.00")
        self.assertTrue(data["transactionId"].startswith("RFND-"))

    def test_order_list_shows_refund_only_for_cancelled_orders(self):
        self.assertIsNone(self.client.get(reverse("customer-order-list")).data[0]["cancellationRefund"])
        self.cancel()
        self.assertEqual(self.client.get(reverse("customer-order-list")).data[0]["cancellationRefund"]["amount"],
                         "5000.00")

    def test_customer_is_emailed_and_notified(self):
        self.cancel()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        self.assertIn("5000.00 TL", mail.outbox[0].body)
        self.assertIn("card ending 4242", mail.outbox[0].body)
        self.assertIn("5000.00 TL", Notification.objects.get(user=self.user).message)

    def test_stock_still_goes_back(self):
        self.cancel()
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 5)

    def test_bank_failure_keeps_the_order_and_the_stock(self):
        with mock.patch("payments.services.bank.refund", side_effect=RefundDeclined("bank down")):
            response = self.cancel()
        self.assertEqual(response.status_code, 502)
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.PROCESSING)  # not cancelled without the refund
        self.assertEqual(self.product.stock, 3)
        self.assertFalse(CancellationRefund.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_cannot_cancel_twice_or_refund_twice(self):
        self.cancel()
        self.assertEqual(self.cancel().status_code, 400)
        self.assertEqual(CancellationRefund.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_shipped_order_cannot_be_cancelled_or_refunded(self):
        advance_status(self.order)
        self.assertEqual(self.cancel().status_code, 400)
        self.assertFalse(CancellationRefund.objects.exists())

    def test_order_without_payment_is_cancelled_without_refund(self):
        cart, _ = Cart.objects.get_or_create(user=self.user)
        add_to_cart(cart, self.product, 1)
        unpaid = place_order(self.user, cart)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("customer-order-cancel", args=[unpaid.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["cancellationRefund"])
        self.assertFalse(CancellationRefund.objects.exists())
