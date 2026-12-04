"""Checkout edge cases and concurrent orders.

Fills gaps not covered by the other suites:
  - a cart where only ONE line is sold out is rejected as a whole, and nothing is emailed
  - paying again after a successful checkout finds an empty cart (no second charge/email)
  - two buyers whose carts hold the same products in opposite order do not deadlock
  - every parallel buyer gets exactly one invoice email, for their own order
  - the buyer who loses the race for the last bottle gets no email
"""
from django.core import mail
from django.test import TransactionTestCase
from django.urls import reverse
from rest_framework.test import APITestCase

from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user
from catalog.models import Product
from orders.models import Invoice, Order
from payments.models import Payment
from payments import test_concurrency as helpers  # module import: keeps its tests from running twice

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


# ---------------------------------------------------------- concurrent orders

class ConcurrentOrderTests(TransactionTestCase):
    """Real threads + real commits, so row locks and on_commit emails actually run."""

    def test_opposite_order_carts_do_not_deadlock(self):
        rose, oud = make_product(stock=5), make_product(stock=5)
        ada, bob = make_user(), make_user()
        helpers.cart_with(ada, rose, 1)
        helpers.cart_with(ada, oud, 1)
        helpers.cart_with(bob, oud, 1)   # Bob adds them the other way round
        helpers.cart_with(bob, rose, 1)

        self.assertEqual(helpers.run_together(ada, bob), [201, 201])  # run_together fails on a hang
        rose.refresh_from_db()
        oud.refresh_from_db()
        self.assertEqual((rose.stock, oud.stock), (3, 3))

    def test_each_parallel_buyer_gets_only_their_own_invoice(self):
        buyers = [make_user() for _ in range(3)]
        for user in buyers:
            helpers.cart_with(user, make_product(stock=3), 1)

        self.assertEqual(helpers.run_together(*buyers), [201] * 3)

        self.assertEqual(len(mail.outbox), 3)
        for user in buyers:
            invoice = Invoice.objects.get(order__user=user)
            sent = [m for m in mail.outbox if m.to == [user.email]]
            self.assertEqual(len(sent), 1, user.email)
            self.assertIn(invoice.number, sent[0].subject)
            self.assertEqual(sent[0].attachments[0][0], f"{invoice.number}.pdf")

    def test_buyer_who_loses_the_last_bottle_gets_no_email(self):
        last = make_product(stock=1)
        ada, bob = make_user(), make_user()
        helpers.cart_with(ada, last, 1)
        helpers.cart_with(bob, last, 1)

        self.assertEqual(helpers.run_together(ada, bob), [201, 400])

        winner = Order.objects.get().user
        self.assertEqual([m.to for m in mail.outbox], [[winner.email]])
