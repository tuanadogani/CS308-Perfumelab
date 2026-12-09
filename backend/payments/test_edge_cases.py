"""Checkout service validation and transaction rollback regressions."""
from unittest.mock import patch

from django.test import TestCase

from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user
from catalog.models import Product
from orders.models import Delivery, Invoice, Order, OrderItem
from payments.models import CreditCard, Payment
from payments.services import checkout


NUMBER = "4242 4242 4242 4242"


class CheckoutEdgeCaseTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.product = make_product(stock=3)
        self.cart = Cart.objects.create(user=self.user)
        add_to_cart(self.cart, self.product, 2)
        self.card = CreditCard.from_number(self.user, NUMBER, "Customer", 12, 2030)

    def test_bank_connection_failure_rolls_back_all_checkout_writes(self):
        with patch("payments.services.bank.charge", side_effect=ConnectionError("bank unavailable")):
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                with self.assertRaises(ConnectionError):
                    checkout(self.user, self.cart, self.card, NUMBER)
        self.assertEqual(callbacks, [])
        for model in (Order, OrderItem, Delivery, Invoice, Payment):
            self.assertFalse(model.objects.exists(), model.__name__)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)
        self.assertEqual(self.cart.items.get().quantity, 2)
