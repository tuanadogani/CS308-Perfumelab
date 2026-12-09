import re
import threading
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, TransactionTestCase
from reportlab.pdfbase import pdfmetrics

from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user

from .invoices import FONT, FONT_BOLD, PRODUCT_WIDTH, render_invoice_pdf, wrap_text
from refunds.models import RefundRequest

from .models import Delivery, Order, OrderStatus
from .services import advance_status, cancel_order, place_order


def cart_with(user, product, qty=1):
    cart, _ = Cart.objects.get_or_create(user=user)
    add_to_cart(cart, product, qty)
    return cart


class CheckoutTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.product = make_product(price="1000.00", stock=5, popularity=0)

    def test_stock_decreases_and_popularity_grows(self):
        place_order(self.user, cart_with(self.user, self.product, 2))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)
        self.assertEqual(self.product.popularity, 2)

    def test_order_snapshots_price_and_total(self):
        order = place_order(self.user, cart_with(self.user, self.product, 2))
        self.product.apply_discount(50)  # later price change must not touch the old order
        item = order.items.get()
        self.assertEqual(item.unit_price, 1000)
        self.assertEqual(order.total, 2000)
        self.assertEqual(item.unit_cost, 500)

    def test_creates_invoice_delivery_and_clears_cart(self):
        cart = cart_with(self.user, self.product)
        order = place_order(self.user, cart)
        self.assertTrue(order.invoice.number.startswith("INV-"))
        self.assertFalse(Delivery.objects.get(order_item__order=order).completed)
        self.assertEqual(cart.items.count(), 0)
        self.assertEqual(order.status, OrderStatus.PROCESSING)

    def test_empty_cart_rejected(self):
        with self.assertRaises(ValidationError):
            place_order(self.user, Cart.objects.create(user=self.user))

    def test_missing_address_rejected(self):
        user = make_user(home_address="")
        with self.assertRaises(ValidationError):
            place_order(user, cart_with(user, self.product))

    def test_insufficient_stock_rolls_everything_back(self):
        cart = cart_with(self.user, self.product, 3)
        self.product.__class__.objects.filter(pk=self.product.pk).update(stock=1)
        with self.assertRaises(ValidationError):
            place_order(self.user, cart)
        self.assertEqual(Order.objects.count(), 0)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 1)

    def test_unpriced_product_cannot_be_ordered_for_free(self):
        # e.g. a line that reached the cart before the add-to-cart check existed
        cart, _ = Cart.objects.get_or_create(user=self.user)
        free = make_product(price="0.00", stock=5)
        cart.items.create(product=free, quantity=1)
        with self.assertRaises(ValidationError):
            place_order(self.user, cart)
        self.assertEqual(Order.objects.count(), 0)
        free.refresh_from_db()
        self.assertEqual(free.stock, 5)


class LifecycleTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.product = make_product(stock=5)
        self.order = place_order(self.user, cart_with(self.user, self.product, 2))

    def test_cancel_processing_order_restocks(self):
        cancel_order(self.order)
        self.order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.CANCELLED)
        self.assertEqual(self.product.stock, 5)

    def test_cannot_cancel_after_shipping(self):
        advance_status(self.order)
        with self.assertRaises(ValidationError):
            cancel_order(self.order)

    def test_cannot_cancel_twice(self):
        cancel_order(self.order)
        with self.assertRaises(ValidationError):
            cancel_order(self.order)

    def test_status_moves_processing_to_delivered(self):
        self.assertEqual(advance_status(self.order).status, OrderStatus.IN_TRANSIT)
        delivered = advance_status(self.order)
        self.assertEqual(delivered.status, OrderStatus.DELIVERED)
        self.assertIsNotNone(delivered.delivered_at)
        self.assertTrue(Delivery.objects.get(order_item__order=delivered).completed)

    def test_cannot_advance_past_delivered(self):
        advance_status(self.order)
        advance_status(self.order)
        with self.assertRaises(ValidationError):
            advance_status(self.order)

    def test_delivery_list_properties(self):
        d = Delivery.objects.get(order_item__order=self.order)
        self.assertEqual((d.customer_id, d.product_id, d.quantity), (self.user.pk, self.product.pk, 2))
        self.assertEqual(d.total_price, self.order.total)


class ConcurrencyTests(TransactionTestCase):
    """Req 18: two customers racing for the last bottle - exactly one may win."""

    def test_last_bottle_sold_only_once(self):
        product = make_product(stock=1)
        users = [make_user() for _ in range(4)]
        carts = [cart_with(u, product) for u in users]
        results, barrier = [], threading.Barrier(len(users))

        def buy(user, cart):
            try:
                barrier.wait()
                place_order(user, cart)
                results.append("ok")
            except ValidationError:
                results.append("rejected")
            finally:
                connection.close()

        threads = [threading.Thread(target=buy, args=(u, c)) for u, c in zip(users, carts)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        product.refresh_from_db()
        self.assertEqual(results.count("ok"), 1)
        self.assertEqual(product.stock, 0)
        self.assertEqual(Order.objects.count(), 1)


from datetime import timedelta
from django.utils import timezone
from rest_framework.test import APITestCase


class SalesInvoiceApiTests(APITestCase):
    def setUp(self):
        self.sales_manager = make_user("sales_manager")
        self.customer = make_user("customer", name="Ross Geller", tax_id="12345678901")
        self.product_manager = make_user("product_manager")
        self.product = make_product(name="Bleu de Chanel", price="1000.00", stock=10)
        self.order = place_order(self.customer, cart_with(self.customer, self.product, 2))
        self.invoice = self.order.invoice

    def test_forbidden_for_customers_and_product_managers(self):
        for user in (self.customer, self.product_manager):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get("/api/sales/invoices/").status_code, 403)
            self.assertEqual(self.client.get(f"/api/sales/invoices/{self.invoice.id}/").status_code, 403)
            self.assertEqual(self.client.get(f"/api/sales/invoices/{self.invoice.id}/pdf/").status_code, 403)


class SalesAnalyticsApiTests(APITestCase):
    def setUp(self):
        self.sales_manager = make_user("sales_manager")
        self.customer = make_user("customer", name="Ross Geller")
        self.product_manager = make_user("product_manager")
        # Product with default cost (50% = 500)
        self.p_default = make_product(name="Bleu de Chanel", price="1000.00", stock=10)
        # Product with specified custom cost (700)
        self.p_custom = make_product(name="Sauvage", price="1000.00", cost="700.00", stock=10)

    def test_revenue_and_profit_calculation_with_default_cost(self):
        # 2 units of p_default (unit_price=1000, unit_cost=500)
        place_order(self.customer, cart_with(self.customer, self.p_default, 2))
        self.client.force_authenticate(self.sales_manager)

        response = self.client.get("/api/sales/analytics/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["totalOrders"], 1)
        self.assertEqual(response.data["totalRevenue"], 2000.0)
        self.assertEqual(response.data["totalCost"], 1000.0)
        self.assertEqual(response.data["profit"], 1000.0)
        self.assertTrue(response.data["isProfit"])
        self.assertEqual(response.data["profitMargin"], 50.0)

    def _refund(self, order, product, status):
        item = order.items.get(product=product)
        RefundRequest.objects.create(order_item=item, amount=item.unit_price * item.quantity, status=status)

    def test_approved_refund_line_is_not_revenue(self):
        cart = cart_with(self.customer, self.p_default, 1)
        add_to_cart(cart, self.p_custom, 1)
        order = place_order(self.customer, cart)
        self._refund(order, self.p_custom, "approved")
        self.client.force_authenticate(self.sales_manager)
        data = self.client.get("/api/sales/revenue/").data
        self.assertEqual(data["totalRevenue"], 1000.0)  # only the kept Bleu de Chanel
        self.assertEqual(data["totalCost"], 500.0)
        self.assertEqual(data["totalOrders"], 1)

    def test_pending_and_rejected_refunds_still_count(self):
        first = place_order(self.customer, cart_with(self.customer, self.p_default, 1))
        self._refund(first, self.p_default, "requested")
        Cart.objects.filter(user=self.customer).delete()
        second = place_order(self.customer, cart_with(self.customer, self.p_custom, 1))
        self._refund(second, self.p_custom, "rejected")
        self.client.force_authenticate(self.sales_manager)
        self.assertEqual(self.client.get("/api/sales/revenue/").data["totalRevenue"], 2000.0)

    def test_fully_refunded_order_disappears_from_the_report(self):
        order = place_order(self.customer, cart_with(self.customer, self.p_default, 2))
        self._refund(order, self.p_default, "approved")
        Order.objects.filter(pk=order.pk).update(status=OrderStatus.REFUNDED)
        self.client.force_authenticate(self.sales_manager)
        data = self.client.get("/api/sales/revenue/").data
        self.assertEqual(data["totalRevenue"], 0.0)
        self.assertEqual(data["totalOrders"], 0)


def page_count(pdf):
    return len(re.findall(rb"/Type /Page[^s]", pdf))


class InvoicePdfTests(TestCase):
    def setUp(self):
        self.user = make_user(name="Ayşe Yılmaz", home_address="Çırağan Cd. No:5, Beşiktaş, İstanbul")
        self.order = place_order(self.user, cart_with(self.user, make_product(stock=5)))

    def test_invoice_fonts_have_turkish_letters(self):
        render_invoice_pdf(self.order.invoice)
        for name in (FONT, FONT_BOLD):
            glyphs = pdfmetrics.getFont(name).face.charToGlyph
            for ch in "çğıİöşüÇĞÖŞÜ":
                self.assertIn(ord(ch), glyphs, f"{name} is missing {ch}")

    def test_invoice_embeds_unicode_font(self):
        self.assertIn(FONT.encode(), render_invoice_pdf(self.order.invoice))

    def test_invoice_render_is_deterministic(self):
        # the stored SHA-256 only stays valid if every render is byte-identical
        self.assertEqual(render_invoice_pdf(self.order.invoice), render_invoice_pdf(self.order.invoice))

    def test_long_text_is_wrapped_to_fit_the_column(self):
        text = "Çırağan Caddesi No:5 Daire:12, Yıldız Mahallesi, Beşiktaş, İstanbul, Türkiye " * 3
        lines = wrap_text(text, FONT, 10, PRODUCT_WIDTH)
        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(pdfmetrics.stringWidth(line, FONT, 10), PRODUCT_WIDTH)
        self.assertEqual(" ".join(lines).split(), text.split())  # nothing is cut off

    def test_short_invoice_fits_on_one_page(self):
        self.assertEqual(page_count(render_invoice_pdf(self.order.invoice)), 1)

    def test_long_order_continues_on_next_page(self):
        cart, _ = Cart.objects.get_or_create(user=self.user)
        for _ in range(60):
            add_to_cart(cart, make_product(stock=5))
        order = place_order(self.user, cart)
        self.assertGreater(page_count(render_invoice_pdf(order.invoice)), 1)


class CustomerOrderApiTests(APITestCase):
    def setUp(self):
        self.user, self.other = make_user(), make_user()
        self.product = make_product(stock=10)
        self.order = place_order(self.user, cart_with(self.user, self.product, 2))
        self.item = self.order.items.get()
        self.base = f"/api/orders/{self.order.pk}/"
        self.refund_url = f"{self.base}items/{self.item.pk}/refund/"
        self.client.force_authenticate(self.user)
        self.routes = [("get", "/api/orders/"), ("get", self.base),
                       ("post", self.base + "cancel/"), ("post", self.refund_url)]

    def deliver(self):
        advance_status(self.order)
        advance_status(self.order)

    def test_other_customers_order_hidden(self):
        self.client.force_authenticate(self.other)
        for method, url in self.routes[1:]:
            with self.subTest(url=url):
                self.assertEqual(getattr(self.client, method)(url).status_code, 404)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.PROCESSING)
        self.assertFalse(RefundRequest.objects.exists())

    def test_exact_30_day_boundary(self):
        self.deliver()
        now = timezone.now()
        Order.objects.filter(pk=self.order.pk).update(created_at=now - timedelta(days=30))
        with patch("refunds.services.timezone.now", return_value=now):
            self.assertEqual(self.client.post(self.refund_url).status_code, 201)

    def test_expired_purchase_rejected_even_if_delivered_today(self):
        self.deliver()
        now = timezone.now()
        Order.objects.filter(pk=self.order.pk).update(created_at=now - timedelta(days=30, microseconds=1))
        with patch("refunds.services.timezone.now", return_value=now):
            self.assertEqual(self.client.post(self.refund_url).status_code, 400)
        self.assertFalse(RefundRequest.objects.exists())
