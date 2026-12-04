"""Checkout edge cases.

Fills gaps not covered by the other suites:
  - a cart where only ONE line is sold out is rejected as a whole, and nothing is emailed
  - paying again after a successful checkout finds an empty cart (no second charge/email)
"""
from django.core import mail
from django.urls import reverse
from rest_framework.test import APITestCase

from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user
from catalog.models import Product
from orders.models import Order
from payments.models import Payment

CARD = {"cardNumber": "4242 4242 4242 4242", "holderName": "Ada Lovelace",
        "expiryMonth": 12, "expiryYear": 2030, "cvv": "123"}


# ---------------------------------------------------------------- edge cases

class CheckoutEdgeCaseTests(APITestCase):
    url = reverse("checkout")

    def setUp(self):
        self.user = make_user(name="Ada Lovelace")
        self.client.force_authenticate(self.user)
        self.cart = Cart.objects.create(user=self.user)

    def test_one_sold_out_line_rejects_the_whole_cart(self):
        in_stock = make_product(stock=5)
        sells_out = make_product(stock=2)
        add_to_cart(self.cart, in_stock, 2)
        add_to_cart(self.cart, sells_out, 2)
        Product.objects.filter(pk=sells_out.pk).update(stock=0)  # someone else bought it

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, CARD, format="json")

        self.assertEqual(response.status_code, 400)
        in_stock.refresh_from_db()
        self.assertEqual(in_stock.stock, 5)  # the line that WAS available is untouched too
        self.assertEqual(self.cart.items.count(), 2)  # cart kept so the customer can fix it
        self.assertFalse(Order.objects.exists())
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_paying_again_after_success_finds_an_empty_cart(self):
        add_to_cart(self.cart, make_product(stock=5), 1)
        with self.captureOnCommitCallbacks(execute=True):
            first = self.client.post(self.url, CARD, format="json")
        with self.captureOnCommitCallbacks(execute=True):
            second = self.client.post(self.url, CARD, format="json")

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 400)
        self.assertIn("empty", second.data["message"])
        self.assertEqual(Payment.objects.count(), 1)  # charged once
        self.assertEqual(len(mail.outbox), 1)  # one invoice email
