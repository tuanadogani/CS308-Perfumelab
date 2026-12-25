"""Delivery addresses on orders are stored encrypted (req 17, SCRUM-87).

The user's home address was already encrypted, but every order copied it in plain text into
Order.shipping_address and Delivery.delivery_address. These tests read the raw database
columns to prove only ciphertext is stored, while every screen still shows the address.
"""
import importlib

from django.apps import apps
from django.db import connection
from django.urls import reverse
from rest_framework.test import APITestCase

from accounts.fields import PREFIX
from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user

from .invoices import invoice_email_body
from .models import Delivery, Order
from .services import place_order

ADDRESS = "Çırağan Cd. No:5 Daire:3, Beşiktaş, İstanbul"


def raw(table, column, pk):
    """What is really in the database column, skipping the field's decryption."""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {column} FROM {table} WHERE id = %s", [pk])
        return cursor.fetchone()[0]


def write_raw(table, column, pk, value):
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {table} SET {column} = %s WHERE id = %s", [value, pk])


class AddressEncryptionTests(APITestCase):
    def setUp(self):
        self.customer = make_user(home_address=ADDRESS)
        cart = Cart.objects.create(user=self.customer)
        add_to_cart(cart, make_product(stock=5), 1)
        self.order = place_order(self.customer, cart)
        self.delivery = Delivery.objects.get(order_item__order=self.order)

    def test_database_holds_only_ciphertext(self):
        for table, column, pk in (("orders_order", "shipping_address", self.order.pk),
                                  ("orders_delivery", "delivery_address", self.delivery.pk)):
            stored = raw(table, column, pk)
            self.assertTrue(stored.startswith(PREFIX), f"{table}.{column} is not encrypted")
            self.assertNotIn("Beşiktaş", stored)

    def test_address_reads_back_unchanged(self):
        self.assertEqual(Order.objects.get(pk=self.order.pk).shipping_address, ADDRESS)
        self.assertEqual(Delivery.objects.get(pk=self.delivery.pk).delivery_address, ADDRESS)

    def test_screens_still_show_the_address(self):
        self.client.force_authenticate(self.customer)
        order = self.client.get(reverse("customer-order-detail", args=[self.order.pk])).data
        self.assertEqual(order["shippingAddress"], ADDRESS)
        invoice = self.client.get(reverse("customer-invoice", args=[self.order.pk])).data
        self.assertEqual(invoice["shippingAddress"], ADDRESS)
        self.client.force_authenticate(make_user("product_manager"))
        deliveries = self.client.get("/api/product-manager/deliveries/").data
        self.assertIn(ADDRESS, str(deliveries))

    def test_invoice_email_shows_the_address(self):
        self.assertIn(ADDRESS, invoice_email_body(Order.objects.get(pk=self.order.pk).invoice))

    def test_a_different_address_typed_at_checkout_is_encrypted_too(self):
        cart, _ = Cart.objects.get_or_create(user=self.customer)
        add_to_cart(cart, make_product(stock=5), 1)
        order = place_order(self.customer, cart, shipping_address="Bağdat Cd. 10, Kadıköy")
        self.assertNotIn("Kadıköy", raw("orders_order", "shipping_address", order.pk))
        self.assertEqual(Order.objects.get(pk=order.pk).shipping_address, "Bağdat Cd. 10, Kadıköy")

    def test_migration_encrypts_old_plain_text_rows_once(self):
        # Orders saved before this change hold the address in plain text.
        write_raw("orders_order", "shipping_address", self.order.pk, ADDRESS)
        write_raw("orders_delivery", "delivery_address", self.delivery.pk, ADDRESS)
        migration = importlib.import_module("orders.migrations.0005_encrypt_addresses")

        migration.encrypt_existing(apps, connection.schema_editor())
        first = raw("orders_order", "shipping_address", self.order.pk)
        self.assertTrue(first.startswith(PREFIX))
        self.assertTrue(raw("orders_delivery", "delivery_address", self.delivery.pk).startswith(PREFIX))
        self.assertEqual(Order.objects.get(pk=self.order.pk).shipping_address, ADDRESS)

        migration.encrypt_existing(apps, connection.schema_editor())  # running again must not double-encrypt
        self.assertEqual(Order.objects.get(pk=self.order.pk).shipping_address, ADDRESS)

    def test_migration_can_be_reversed(self):
        migration = importlib.import_module("orders.migrations.0005_encrypt_addresses")
        migration.decrypt_existing(apps, connection.schema_editor())
        self.assertEqual(raw("orders_order", "shipping_address", self.order.pk), ADDRESS)
        self.assertEqual(raw("orders_delivery", "delivery_address", self.delivery.pk), ADDRESS)
