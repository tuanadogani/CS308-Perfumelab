"""Customers, sales managers and product managers working at the same moment (SCRUM-86, req 18).

Each test starts many requests on separate threads at the same instant - one database
connection per thread, like separate users - and then checks that the shop's data still adds
up: no crash, no customer charged a mix of old and new prices, no order both shipped and
cancelled, no stock lost or created.
Needs PostgreSQL (the project database); SQLite queues writes, so the races never happen there.
"""
import threading
import time
from decimal import Decimal

from django.db import connection, transaction

from django.urls import reverse
from rest_framework.test import APIClient

from django.test import TransactionTestCase

from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user
from catalog.models import Product
from orders.models import Order, OrderItem, OrderStatus
from orders.services import place_order
from payments.models import CancellationRefund, Payment
from reviews.models import Comment
from wishlist.models import Notification, WishlistItem

from .test_performance import CARD, run_in_parallel

PM = "/api/product-manager/"


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def checkout(user):
    return client_for(user).post(reverse("checkout"), CARD, format="json").status_code


def paid_order(user, *lines):
    """A paid 'processing' order for `user` with (product, quantity) lines."""
    cart, _ = Cart.objects.get_or_create(user=user)
    for product, quantity in lines:
        add_to_cart(cart, product, quantity)
    response = client_for(user).post(reverse("checkout"), CARD, format="json")
    assert response.status_code == 201, response.data
    return Order.objects.get(pk=response.data["order"]["id"])


def assert_orders_add_up(test):
    """Every order's total is the sum of its lines and matches what the bank charged."""
    for order in Order.objects.prefetch_related("items"):
        test.assertEqual(order.total, sum(item.line_total for item in order.items.all()), f"order {order.pk}")
        payment = Payment.objects.filter(order=order).first()
        if payment is not None:
            test.assertEqual(payment.amount, order.total, f"payment of order {order.pk}")
            test.assertEqual(order.invoice.total, order.total, f"invoice of order {order.pk}")


class MixedRoleConcurrencyTests(TransactionTestCase):

    def test_customers_sales_and_product_managers_all_at_once(self):
        """10 customers check out while managers discount, restock, ship, moderate and run reports."""
        perfume = make_product(name="Bleu", price="1000.00", stock=30)
        other = make_product(name="Rose", price="500.00", stock=30)
        customers = [make_user() for _ in range(10)]
        for user in customers:
            add_to_cart(Cart.objects.create(user=user), perfume, 1)
        fan = make_user()  # has the discounted perfume in their wishlist
        WishlistItem.objects.create(user=fan, product=perfume)
        to_ship = [paid_order(make_user(), (other, 1)) for _ in range(3)]
        comment = Comment.objects.create(user=fan, product=perfume, text="Lovely")
        sales, product_manager = make_user("sales_manager"), make_user("product_manager")
        sm, pm = client_for(sales), client_for(product_manager)

        jobs = [lambda u=u: checkout(u) for u in customers]
        jobs += [
            lambda: sm.post(reverse("sales-set-discount"),
                            {"product_ids": [perfume.pk], "discount_rate": "20"}, format="json").status_code,
            lambda: sm.get(reverse("sales-invoice-list")).status_code,
            lambda: sm.get(reverse("sales-analytics")).status_code,
            lambda: pm.patch(f"{PM}products/{other.pk}/", {"stock": 100}, format="json").status_code,
            lambda: pm.patch(f"{PM}comments/{comment.pk}/", {"approve": True}, format="json").status_code,
        ]
        jobs += [lambda o=o: pm.patch(f"{PM}orders/{o.pk}/status/", {"status": "in_transit"},
                                      format="json").status_code for o in to_ship]
        results = run_in_parallel(jobs)

        self.assertEqual(results[:10], [201] * 10, "every customer could pay")
        self.assertEqual(results[10:], [200] * 8, "every manager action succeeded")

        perfume.refresh_from_db()
        self.assertEqual((perfume.price, perfume.discount_rate), (Decimal("800.00"), Decimal("20.00")))
        self.assertEqual(perfume.stock, 20)  # 30 - 10 sold: no sale lost or counted twice
        # Each customer paid either the old or the new price - never anything in between.
        paid_prices = set(OrderItem.objects.filter(product=perfume).values_list("unit_price", flat=True))
        self.assertLessEqual(paid_prices, {Decimal("1000.00"), Decimal("800.00")})
        assert_orders_add_up(self)

        self.assertEqual(Notification.objects.filter(user=fan, product=perfume).count(), 1)
        self.assertEqual(Order.objects.filter(pk__in=[o.pk for o in to_ship],
                                              status=OrderStatus.IN_TRANSIT).count(), 3)
        comment.refresh_from_db()
        self.assertTrue(comment.approved)
        other.refresh_from_db()
        self.assertEqual(other.stock, 100)  # the product manager's restock is kept

    def test_moderating_a_comment_does_not_lock_the_product(self):
        """Bug: approving a comment also locked its product row, so it deadlocked with checkouts/discounts.

        A checkout holds the product's lock; the product manager's approval must not have to wait for it.
        """
        product = make_product(stock=5)
        comment = Comment.objects.create(user=make_user(), product=product, text="Nice")
        pm = client_for(make_user("product_manager"))
        product_locked, approval_done = threading.Event(), threading.Event()

        def hold_product_lock():  # stands in for a checkout that is busy with this product
            try:
                with transaction.atomic():
                    Product.objects.select_for_update().get(pk=product.pk)
                    product_locked.set()
                    approval_done.wait(timeout=5)
            finally:
                connection.close()

        holder = threading.Thread(target=hold_product_lock)
        holder.start()
        product_locked.wait(timeout=5)
        start = time.perf_counter()
        try:
            code = pm.patch(f"{PM}comments/{comment.pk}/", {"approve": True}, format="json").status_code
            waited = time.perf_counter() - start
        finally:
            approval_done.set()
            holder.join(timeout=10)
        self.assertEqual(code, 200)
        self.assertLess(waited, 2, "approving a comment waited for the product's lock")

    def test_discount_on_two_products_is_seen_whole_or_not_at_all(self):
        """While the sales manager discounts two perfumes in one step, nobody pays a half-discounted cart."""
        a = make_product(price="1000.00", stock=20)
        b = make_product(price="600.00", stock=20)
        customers = [make_user() for _ in range(10)]
        for user in customers:
            cart = Cart.objects.create(user=user)
            add_to_cart(cart, a, 1)
            add_to_cart(cart, b, 1)
        sm = client_for(make_user("sales_manager"))
        discount = lambda: sm.post(reverse("sales-set-discount"),
                                   {"product_ids": [a.pk, b.pk], "discount_rate": "50"}, format="json").status_code
        customer_jobs = [lambda u=u: checkout(u) for u in customers]
        results = run_in_parallel(customer_jobs[:5] + [discount] + customer_jobs[5:])

        self.assertEqual(results, [201] * 5 + [200] + [201] * 5)
        for order in Order.objects.all():
            self.assertIn(order.total, (Decimal("1600.00"), Decimal("800.00")),
                          f"order {order.pk} mixed an old and a new price")
        assert_orders_add_up(self)

    def test_customer_cancels_while_product_manager_ships_the_same_order(self):
        """Exactly one of 'cancel' and 'ship' wins for each order, and money and stock follow it."""
        product = make_product(price="700.00", stock=20)
        orders = [paid_order(make_user(), (product, 2)) for _ in range(6)]  # stock 20 -> 8
        pm = client_for(make_user("product_manager"))

        jobs = []
        for order in orders:
            jobs.append(lambda o=order: client_for(o.user).post(
                reverse("customer-order-cancel", args=[o.pk])).status_code)
            jobs.append(lambda o=order: pm.patch(f"{PM}orders/{o.pk}/status/", {"status": "in_transit"},
                                                  format="json").status_code)
        results = run_in_parallel(jobs)

        cancelled = 0
        for i, order in enumerate(orders):
            cancel_code, ship_code = results[2 * i], results[2 * i + 1]
            self.assertEqual(sorted([cancel_code, ship_code]), [200, 400], f"order {order.pk}: one must win")
            order.refresh_from_db()
            refunded = CancellationRefund.objects.filter(payment__order=order).exists()
            if cancel_code == 200:
                cancelled += 1
                self.assertEqual(order.status, OrderStatus.CANCELLED)
                self.assertTrue(refunded, f"cancelled order {order.pk} was not refunded")
            else:
                self.assertEqual(order.status, OrderStatus.IN_TRANSIT)
                self.assertFalse(refunded, f"shipped order {order.pk} was refunded")
        product.refresh_from_db()
        self.assertEqual(product.stock, 8 + 2 * cancelled)  # only cancelled orders give stock back

    def test_product_manager_removes_a_product_while_customers_check_out(self):
        product = make_product(price="900.00", stock=20)
        customers = [make_user() for _ in range(8)]
        for user in customers:
            add_to_cart(Cart.objects.create(user=user), product, 1)
        pm = client_for(make_user("product_manager"))
        remove = lambda: pm.delete(f"{PM}products/{product.pk}/").status_code
        customer_jobs = [lambda u=u: checkout(u) for u in customers]
        results = run_in_parallel(customer_jobs[:4] + [remove] + customer_jobs[4:])

        self.assertEqual(results[4], 204)
        buyers = results[:4] + results[5:]
        self.assertTrue(set(buyers) <= {201, 400}, f"unexpected responses: {buyers}")  # sold or refused, no crash
        sold = buyers.count(201)
        product.refresh_from_db()
        self.assertFalse(product.active)
        self.assertEqual(product.stock, 20 - sold)
        self.assertEqual(Order.objects.count(), sold)
        assert_orders_add_up(self)
        # After the removal the product can no longer be ordered.
        late = make_user()
        Cart.objects.create(user=late).items.create(product=product, quantity=1)
        self.assertEqual(checkout(late), 400)

    def test_sales_reports_stay_consistent_while_orders_come_in(self):
        product = make_product(price="250.00", stock=50)
        customers = [make_user() for _ in range(10)]
        for user in customers:
            add_to_cart(Cart.objects.create(user=user), product, 2)
        sm = client_for(make_user("sales_manager"))
        reports = []

        def read_report():
            response = sm.get(reverse("sales-invoice-list"))
            reports.append(response.data)
            return response.status_code

        jobs = [lambda u=u: checkout(u) for u in customers] + [read_report] * 5
        results = run_in_parallel(jobs)
        self.assertEqual(results, [201] * 10 + [200] * 5)
        for report in reports:  # a report taken mid-way shows only complete invoices
            for invoice in report if isinstance(report, list) else report.get("results", []):
                self.assertEqual(Decimal(str(invoice["total"])), Decimal("500.00"))
        self.assertEqual(len(sm.get(reverse("sales-invoice-list")).data), 10)
