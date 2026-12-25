from decimal import Decimal
from types import SimpleNamespace

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.test import TestCase

from accounts.support_context import get_support_customer_context
from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user
from orders.services import advance_status, place_order
from wishlist.models import WishlistItem


class SupportCustomerContextTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.agent = make_user("support_agent")
        cls.customer = make_user(name="Ada Customer", tax_id="12345678901")

    def conversation(self, **overrides):
        # SCRUM-65 has no Conversation model yet; mimic only its agreed fields.
        return SimpleNamespace(**{
            "customer_id": self.customer.pk,
            "assigned_agent_id": self.agent.pk,
            **overrides,
        })

    def context(self, **overrides):
        return get_support_customer_context(agent=self.agent, conversation=self.conversation(**overrides))

    def test_assigned_agent_gets_owned_data_and_purchase_time_prices(self):
        product = make_product(price="1000.00", stock=10)
        cart = Cart.objects.create(user=self.customer)
        add_to_cart(cart, product, 2)
        delivered = place_order(self.customer, cart)
        advance_status(delivered)
        advance_status(delivered)
        product.apply_discount(20)
        add_to_cart(cart, product)
        newest = place_order(self.customer, cart)
        add_to_cart(cart, product, 2)
        WishlistItem.objects.create(user=self.customer, product=product)

        other = make_user()
        other_cart = Cart.objects.create(user=other)
        other_product = make_product(name="Other customer's product")
        add_to_cart(other_cart, other_product)
        place_order(other, other_cart)
        add_to_cart(other_cart, other_product)
        WishlistItem.objects.create(user=other, product=other_product)

        data = self.context()
        self.assertFalse(data["isGuest"])
        self.assertEqual(data["customer"]["id"], self.customer.pk)
        self.assertEqual(data["customer"]["homeAddress"], self.customer.home_address)
        self.assertEqual([order["id"] for order in data["orders"]], [newest.pk, delivered.pk])
        self.assertEqual(data["orders"][1]["status"], "delivered")
        self.assertIsNotNone(data["orders"][1]["deliveredAt"])
        self.assertEqual(data["orders"][1]["items"][0]["unitPrice"], "1000.00")
        self.assertEqual(data["cart"]["itemCount"], 2)
        self.assertEqual(data["cart"]["total"], "1600.00")
        self.assertEqual(data["wishlist"][0]["price"], "800.00")
        self.assertNotIn(other_product.name, str(data))
        self.assertEqual(set(data["customer"]), {"id", "name", "email", "homeAddress"})
        self.assertEqual(set(data["orders"][0]), {
            "id", "status", "total", "createdAt", "deliveredAt", "shippingAddress", "items",
        })
        self.assertNotIn("unitCost", str(data))
        self.assertNotIn("password", str(data))
        self.assertNotIn("taxId", str(data))

    def test_guests_have_no_linked_account_data(self):
        with self.assertNumQueries(0):
            data = self.context(customer_id=None)
        self.assertTrue(data["isGuest"])
        self.assertIsNone(data["customer"])
        self.assertEqual(data["orders"], [])
        self.assertEqual(data["wishlist"], [])
        self.assertEqual(data["cart"], {"items": [], "itemCount": 0, "total": "0.00"})

    def test_wrong_roles_unassigned_and_other_agents_are_rejected_before_data_queries(self):
        other_agent = make_user("support_agent")
        inactive_agent = make_user("support_agent", is_active=False)
        actors = [AnonymousUser(), self.customer, make_user("sales_manager"),
                  make_user("product_manager"), other_agent, inactive_agent]
        for actor in actors:
            with self.subTest(actor=actor.pk), self.assertNumQueries(0):
                with self.assertRaises(PermissionDenied):
                    get_support_customer_context(agent=actor, conversation=self.conversation())
        with self.assertNumQueries(0), self.assertRaises(PermissionDenied):
            self.context(assigned_agent_id=None)

    def test_empty_customer_context_does_not_create_cart_or_other_records(self):
        self.assertFalse(Cart.objects.filter(user=self.customer).exists())
        data = self.context()
        self.assertEqual(data["orders"], [])
        self.assertEqual(data["wishlist"], [])
        self.assertEqual(data["cart"]["total"], "0.00")
        self.assertFalse(Cart.objects.filter(user=self.customer).exists())

    def test_non_customer_account_cannot_be_linked_as_customer(self):
        with self.assertRaises(PermissionDenied):
            self.context(customer_id=self.agent.pk)

    def test_query_count_is_bounded_and_reading_does_not_modify_stock_or_cart(self):
        cart = Cart.objects.create(user=self.customer)
        products = []
        for _ in range(4):
            product = make_product(stock=10)
            products.append(product)
            add_to_cart(cart, product)
            place_order(self.customer, cart)
            WishlistItem.objects.create(user=self.customer, product=product)
        for product in products:
            add_to_cart(cart, product)
        before = list(cart.items.values_list("product_id", "quantity", "product__stock", "product__price"))
        with self.assertNumQueries(5):
            data = self.context()
        self.assertEqual(len(data["orders"]), 4)
        self.assertEqual(len(data["wishlist"]), 4)
        self.assertEqual(Decimal(data["cart"]["total"]), Decimal("4000.00"))
        self.assertEqual(list(cart.items.values_list("product_id", "quantity", "product__stock", "product__price")), before)
