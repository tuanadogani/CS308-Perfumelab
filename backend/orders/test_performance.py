"""Performance & concurrency tests (SCRUM-48, req 18).

Load:        12+ customers shop at the same moment (search, product page, cart, checkout).
Stock:       buyers and cancellations running in parallel keep the stock exact; a double
             click on "cancel" refunds only once.
Cart:        add / change / remove stay under 500 ms; showing the cart costs the same number
             of database queries for 1 line or 20 (no N+1).
Search:      a 500-product catalog is searched, filtered and sorted under 500 ms, with a
             fixed number of queries whatever the catalog size.

Concurrency tests use TransactionTestCase + real threads (one database connection per thread,
like separate web requests) and need PostgreSQL, the project database.
Run with PERF_REPORT=1 to print the measured response times:
    PERF_REPORT=1 python manage.py test orders.test_performance --keepdb
"""
import os
import statistics
import threading
import time

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user
from catalog.models import NoteFamily, Product
from orders.models import Invoice, Order, OrderStatus
from payments.models import CancellationRefund, Payment

CARD = {"cardNumber": "4242424242424242", "holderName": "Buyer", "expiryMonth": 12,
        "expiryYear": 2030, "cvv": "123"}
CART_LIMIT_MS = 500     # SCRUM-48: cart operations must answer in under 500 ms
SEARCH_LIMIT_MS = 500   # same target for search on a large catalog
UNDER_LOAD_LIMIT_MS = 1000  # one request while 12 customers shop at the same time
# Checkout is CPU-heavy on purpose: the card number is checked against its salted PBKDF2 hash
# (req 17), ~200 ms per check. With 12 payments at once they queue for the CPU, so the limit is wider.
CHECKOUT_UNDER_LOAD_LIMIT_MS = 5000


def report(title, timings_ms):
    """Print min / average / p95 / max when PERF_REPORT=1 (kept quiet in normal test runs)."""
    if not os.environ.get("PERF_REPORT") or not timings_ms:
        return
    ordered = sorted(timings_ms)
    p95 = ordered[max(0, round(len(ordered) * 0.95) - 1)]
    print(f"\n  {title}: n={len(ordered)} min={ordered[0]:.0f}ms avg={statistics.mean(ordered):.0f}ms "
          f"p95={p95:.0f}ms max={ordered[-1]:.0f}ms")


def timed(call):
    start = time.perf_counter()
    response = call()
    return response, (time.perf_counter() - start) * 1000


def run_in_parallel(jobs):
    """Start every job at the same instant on its own thread / database connection.

    Returns each job's result, or the exception's name if it crashed (so a crash fails the
    assertion instead of being lost inside a thread).
    """
    barrier = threading.Barrier(len(jobs))
    results = [None] * len(jobs)

    def run(index, job):
        try:
            barrier.wait(timeout=10)
            results[index] = job()
        except Exception as exc:
            results[index] = type(exc).__name__
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(i, job)) for i, job in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads), "a thread hung (deadlock?)"
    return results


class ConcurrentShoppingLoadTests(TransactionTestCase):
    """Many customers using the shop at the same moment."""

    CUSTOMERS = 12

    def test_twelve_customers_shop_and_pay_at_the_same_time(self):
        products = [make_product(name=f"Load scent {i}", price="400.00", stock=50) for i in range(4)]
        customers = [make_user() for _ in range(self.CUSTOMERS)]

        def shop(user, product):
            client = APIClient()
            client.force_authenticate(user)
            steps = [
                ("search", lambda: client.get(reverse("product-list"), {"q": "Load scent"})),
                ("product page", lambda: client.get(reverse("product-detail", args=[product.pk]))),
                ("add to cart", lambda: client.post(reverse("cart-items"),
                                                    {"productId": product.pk, "quantity": 2}, format="json")),
                ("view cart", lambda: client.get(reverse("cart"))),
                ("checkout", lambda: client.post(reverse("checkout"), CARD, format="json")),
            ]
            return [(name, *timed(call)) for name, call in steps]

        jobs = [lambda u=u, p=products[i % 4]: shop(u, p) for i, u in enumerate(customers)]
        results = run_in_parallel(jobs)

        crashes = [r for r in results if isinstance(r, str)]
        self.assertEqual(crashes, [], "some customers' requests crashed")
        expected = {"search": 200, "product page": 200, "add to cart": 201, "view cart": 200, "checkout": 201}
        timings = {}
        for steps in results:
            for name, response, ms in steps:
                self.assertEqual(response.status_code, expected[name], f"{name}: {getattr(response, 'data', '')}")
                limit = CHECKOUT_UNDER_LOAD_LIMIT_MS if name == "checkout" else UNDER_LOAD_LIMIT_MS
                self.assertLess(ms, limit, f"{name} took {ms:.0f} ms under load")
                timings.setdefault(name, []).append(ms)
        for name, values in timings.items():
            report(f"{self.CUSTOMERS} parallel customers - {name}", values)

        # Every purchase is recorded exactly once and the stock adds up.
        self.assertEqual(Order.objects.count(), self.CUSTOMERS)
        self.assertEqual(Payment.objects.count(), self.CUSTOMERS)
        numbers = sorted(int(n[4:]) for n in Invoice.objects.values_list("number", flat=True))
        self.assertEqual(numbers, list(range(numbers[0], numbers[0] + self.CUSTOMERS)))  # unique, no gaps
        stock_left = sum(Product.objects.filter(pk__in=[p.pk for p in products]).values_list("stock", flat=True))
        self.assertEqual(stock_left, 4 * 50 - 2 * self.CUSTOMERS)  # each customer bought 2

    def test_buyers_and_cancellations_in_parallel_keep_stock_exact(self):
        product = make_product(price="300.00", stock=10)
        cancellers = [make_user() for _ in range(5)]
        buyers = [make_user() for _ in range(8)]
        orders = []
        for user in cancellers:  # 5 orders of 1 already placed: stock 10 -> 5
            client = APIClient()
            client.force_authenticate(user)
            client.post(reverse("cart-items"), {"productId": product.pk, "quantity": 1}, format="json")
            orders.append(client.post(reverse("checkout"), CARD, format="json").data["order"]["id"])
        for user in buyers:
            add_to_cart(Cart.objects.create(user=user), product, 1)

        def cancel(user, order_id):
            client = APIClient()
            client.force_authenticate(user)
            return client.post(reverse("customer-order-cancel", args=[order_id])).status_code

        def buy(user):
            client = APIClient()
            client.force_authenticate(user)
            return client.post(reverse("checkout"), CARD, format="json").status_code

        jobs = ([lambda u=u, o=o: cancel(u, o) for u, o in zip(cancellers, orders)]
                + [lambda u=u: buy(u) for u in buyers])
        results = run_in_parallel(jobs)

        self.assertEqual(results[:5], [200] * 5, "every cancellation succeeds")
        bought = results[5:].count(201)
        self.assertEqual(results[5:].count(201) + results[5:].count(400), 8, results[5:])
        product.refresh_from_db()
        # 10 in stock - 5 bought earlier + 5 returned by cancellations - what the 8 buyers got
        self.assertEqual(product.stock, 10 - bought)
        self.assertGreaterEqual(product.stock, 0)
        self.assertEqual(CancellationRefund.objects.count(), 5)
        self.assertEqual(Order.objects.filter(status=OrderStatus.PROCESSING).count(), bought)

    def test_double_click_on_cancel_refunds_only_once(self):
        user, product = make_user(), make_product(price="900.00", stock=3)
        client = APIClient()
        client.force_authenticate(user)
        client.post(reverse("cart-items"), {"productId": product.pk, "quantity": 1}, format="json")
        order_id = client.post(reverse("checkout"), CARD, format="json").data["order"]["id"]

        def cancel():
            c = APIClient()
            c.force_authenticate(user)
            return c.post(reverse("customer-order-cancel", args=[order_id])).status_code

        self.assertEqual(sorted(run_in_parallel([cancel, cancel, cancel])), [200, 400, 400])
        self.assertEqual(CancellationRefund.objects.count(), 1)
        product.refresh_from_db()
        self.assertEqual(product.stock, 3)  # restocked once, not three times


class CartPerformanceTests(APITestCase):
    """SCRUM-48: add / remove items quickly, every cart call under 500 ms."""

    def setUp(self):
        self.user = make_user()
        self.client.force_authenticate(self.user)
        self.products = [make_product(price="250.00", stock=20) for _ in range(20)]

    def test_cart_operations_answer_under_500ms(self):
        timings = []
        for product in self.products:
            response, ms = timed(lambda: self.client.post(
                reverse("cart-items"), {"productId": product.pk, "quantity": 1}, format="json"))
            self.assertEqual(response.status_code, 201)
            timings.append(ms)
        for product in self.products[:10]:
            response, ms = timed(lambda: self.client.patch(
                reverse("cart-item", args=[product.pk]), {"quantity": 3}, format="json"))
            self.assertEqual(response.status_code, 200)
            timings.append(ms)
        for product in self.products[10:]:
            response, ms = timed(lambda: self.client.delete(reverse("cart-item", args=[product.pk])))
            self.assertEqual(response.status_code, 200)
            timings.append(ms)
        response, ms = timed(lambda: self.client.get(reverse("cart")))
        timings.append(ms)
        self.assertEqual(response.data["itemCount"], 30)
        report("cart add / update / remove / view", timings)
        self.assertLess(max(timings), CART_LIMIT_MS, f"slowest cart call took {max(timings):.0f} ms")

    def test_viewing_the_cart_does_not_query_once_per_line(self):
        def queries_to_view_cart():
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(reverse("cart")).status_code, 200)
            return len(ctx)

        cart, _ = Cart.objects.get_or_create(user=self.user)
        add_to_cart(cart, self.products[0], 1)
        one_line = queries_to_view_cart()
        for product in self.products[1:]:
            add_to_cart(cart, product, 1)
        twenty_lines = queries_to_view_cart()
        self.assertEqual(twenty_lines, one_line, "the cart page runs extra queries for every line (N+1)")


class SearchPerformanceTests(TestCase):
    """SCRUM-48: search and filters on a large catalog stay fast and use a fixed number of queries."""

    CATALOG_SIZE = 500

    @classmethod
    def setUpTestData(cls):
        fresh, woody, floral = (NoteFamily.objects.create(name=n) for n in ("Fresh", "Woody", "Floral"))
        brands = ["Atelier", "Maison Nord", "Verde"]
        through = Product.families.through
        links = []
        for i in range(cls.CATALOG_SIZE):
            product = make_product(name=f"Scent {i} {'citrus' if i % 3 == 0 else 'amber'}",
                                   price=f"{100 + i}.00", stock=i % 7, brand=brands[i % 3])
            links.append(through(product_id=product.pk, notefamily_id=fresh.pk if i % 2 else woody.pk))
            if i % 5 == 0:
                links.append(through(product_id=product.pk, notefamily_id=floral.pk))
        through.objects.bulk_create(links)

    def search(self, **params):
        response, ms = timed(lambda: self.client.get(reverse("product-list"), params))
        self.assertEqual(response.status_code, 200)
        return response, ms

    def test_search_and_filters_answer_under_500ms(self):
        cases = [
            {},  # the whole catalog
            {"q": "citrus"},
            {"q": "scent", "sort": "price_asc"},
            {"brand": "Atelier", "sort": "price_desc"},
            {"family": ["Fresh", "Floral"], "sort": "popularity"},  # several filters together
            {"q": "amber", "brand": "Verde", "family": "Woody", "sort": "price_asc"},
        ]
        timings = []
        for params in cases:
            response, ms = self.search(**params)
            timings.append(ms)
            self.assertLess(ms, SEARCH_LIMIT_MS, f"search {params} took {ms:.0f} ms")
        report(f"search / filter on {self.CATALOG_SIZE} products", timings)

    def test_filters_return_the_right_products(self):
        data = self.search(q="amber", brand="Verde", family="Woody")[0].data
        self.assertTrue(data)
        for product in data:
            self.assertIn("amber", product["name"])
            self.assertEqual(product["brand"], "Verde")
            self.assertIn("Woody", product["families"])
        prices = [p["price"] for p in self.search(sort="price_asc")[0].data]
        self.assertEqual(prices, sorted(prices))
        self.assertEqual(len(self.search()[0].data), self.CATALOG_SIZE)  # sold-out products stay searchable

    def test_query_count_does_not_grow_with_the_catalog(self):
        def queries(**params):
            with CaptureQueriesContext(connection) as ctx:
                self.search(**params)
            return len(ctx)

        full = queries()
        Product.objects.filter(pk__in=Product.objects.order_by("pk").values("pk")[10:]).delete()
        small = queries()
        self.assertEqual(full, small, "listing products runs extra queries per product (N+1)")
        self.assertLessEqual(full, 5)

    def test_filter_sidebar_is_fast(self):
        response, ms = timed(lambda: self.client.get(reverse("filter-options")))
        self.assertEqual(response.status_code, 200)
        self.assertLess(ms, SEARCH_LIMIT_MS)
        self.assertEqual({b["name"]: b["count"] for b in response.data["brands"]},
                         {"Atelier": 167, "Maison Nord": 167, "Verde": 166})
