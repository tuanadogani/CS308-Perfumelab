"""Role separation across the whole API (req 17, SCRUM-87).

1. ACCESS lists every API route with the roles that may call each method. The test calls every
   route with all five kinds of caller (guest, customer, sales manager, product manager, support
   agent) and checks that everyone else is refused: 401 for guests, 403 for the wrong role.
2. A new route that is not in ACCESS fails the test, so nobody can add an endpoint without
   deciding who may use it.
3. Ownership: a customer can never reach another customer's orders, invoices or comments, and a
   support agent never sees a chat claimed by another agent - they get "not found" (404), so
   they cannot even learn that it exists.
"""
import uuid

from django.core.cache import cache
from django.urls import URLResolver, get_resolver, reverse
from rest_framework.test import APIClient, APITestCase

from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user
from chat.services import claim_conversation, start_conversation
from orders.services import advance_status, place_order
from reviews.models import Comment

GUEST, CUSTOMER, SALES, PRODUCT, SUPPORT = "guest", "customer", "sales_manager", "product_manager", "support_agent"
ROLES = [GUEST, CUSTOMER, SALES, PRODUCT, SUPPORT]
EVERYONE = set(ROLES)
SIGNED_IN = EVERYONE - {GUEST}
# Chat routes are open at the permission layer (guests may chat with a secret token) and check
# access per conversation instead: for a conversation the caller is not part of, everyone gets 404.
PER_CONVERSATION = "per-conversation"

# route -> {HTTP method: roles allowed}
ACCESS = {
    # accounts
    "api/auth/register/": {"POST": EVERYONE},
    "api/auth/login/": {"POST": EVERYONE},
    "api/auth/refresh/": {"POST": EVERYONE},
    "api/auth/logout/": {"POST": SIGNED_IN},
    "api/auth/me/": {"GET": SIGNED_IN},
    "api/health/": {"GET": EVERYONE},
    # public shop
    "api/products/": {"GET": EVERYONE},
    "api/products/<int:pk>/": {"GET": EVERYONE},
    "api/products/<int:pk>/image/": {"GET": EVERYONE},
    "api/categories/": {"GET": EVERYONE},
    "api/filters/": {"GET": EVERYONE},
    "api/products/<int:pk>/comments/": {"GET": EVERYONE, "POST": {CUSTOMER}},
    # customer
    "api/products/<int:pk>/rating/": {"GET": {CUSTOMER}, "PUT": {CUSTOMER}},
    "api/comments/<int:pk>/": {"PATCH": {CUSTOMER}},
    "api/cart/": {"GET": {CUSTOMER}, "DELETE": {CUSTOMER}},
    "api/cart/items/": {"POST": {CUSTOMER}},
    "api/cart/items/<int:product_id>/": {"PATCH": {CUSTOMER}, "DELETE": {CUSTOMER}},
    "api/cart/merge/": {"POST": {CUSTOMER}},
    "api/checkout/": {"POST": {CUSTOMER}},
    "api/cards/": {"GET": {CUSTOMER}},
    "api/orders/": {"GET": {CUSTOMER}},
    "api/orders/<int:pk>/": {"GET": {CUSTOMER}},
    "api/orders/<int:pk>/cancel/": {"POST": {CUSTOMER}},
    "api/orders/<int:pk>/items/<int:item_pk>/refund/": {"POST": {CUSTOMER}},
    "api/orders/<int:pk>/invoice/": {"GET": {CUSTOMER}},
    "api/orders/<int:pk>/invoice/pdf/": {"GET": {CUSTOMER}},
    # any signed-in user (staff receive no discount emails, see wishlist/services.py)
    "api/wishlist/": {"GET": SIGNED_IN},
    "api/wishlist/<int:pk>/": {"PUT": SIGNED_IN, "DELETE": SIGNED_IN},
    "api/notifications/": {"GET": SIGNED_IN},
    "api/notifications/<int:pk>/read/": {"POST": SIGNED_IN, "PATCH": SIGNED_IN},
    "api/notifications/read-all/": {"POST": SIGNED_IN},
    # sales manager
    "api/sales/products/": {"GET": {SALES}},
    "api/sales/products/<int:pk>/price/": {"PATCH": {SALES}},
    "api/sales/discounts/": {"POST": {SALES}},
    "api/sales/invoices/": {"GET": {SALES}},
    "api/sales/invoices/<int:pk>/": {"GET": {SALES}},
    "api/sales/invoices/<int:pk>/pdf/": {"GET": {SALES}},
    "api/sales/analytics/": {"GET": {SALES}},
    "api/sales/revenue/": {"GET": {SALES}},
    "api/sales/refunds/": {"GET": {SALES}},
    "api/sales/refunds/<int:pk>/": {"GET": {SALES}},
    "api/sales/refunds/<int:pk>/receive/": {"POST": {SALES}},
    "api/sales/refunds/<int:pk>/decision/": {"POST": {SALES}},
    # product manager
    "api/product-manager/products/": {"GET": {PRODUCT}, "POST": {PRODUCT}},
    "api/product-manager/products/<int:pk>/": {"GET": {PRODUCT}, "PATCH": {PRODUCT}, "DELETE": {PRODUCT}},
    "api/product-manager/categories/": {"GET": {PRODUCT}, "POST": {PRODUCT}},
    "api/product-manager/categories/<int:pk>/": {"GET": {PRODUCT}, "PUT": {PRODUCT}, "PATCH": {PRODUCT},
                                                 "DELETE": {PRODUCT}},
    "api/product-manager/deliveries/": {"GET": {PRODUCT}},
    "api/product-manager/orders/<int:pk>/status/": {"PATCH": {PRODUCT}},
    "api/product-manager/comments/": {"GET": {PRODUCT}},
    "api/product-manager/comments/<int:pk>/": {"PATCH": {PRODUCT}},
    "api/product-manager/invoices/": {"GET": {PRODUCT}},
    "api/product-manager/invoices/<int:pk>/": {"GET": {PRODUCT}},
    "api/product-manager/invoices/<int:pk>/pdf/": {"GET": {PRODUCT}},
    # live chat (req 13)
    "api/chat/conversations/": {"GET": {SUPPORT}, "POST": {GUEST, CUSTOMER}},
    "api/chat/conversations/<uuid:pk>/claim/": {"POST": {SUPPORT}},
    "api/chat/conversations/<uuid:pk>/context/": {"GET": {SUPPORT}},
    "api/chat/conversations/<uuid:pk>/": {"GET": PER_CONVERSATION},
    "api/chat/conversations/<uuid:pk>/close/": {"POST": PER_CONVERSATION},
    "api/chat/conversations/<uuid:pk>/attachments/": {"POST": PER_CONVERSATION},
    "api/chat/conversations/<uuid:pk>/attachments/<int:attachment_id>/": {"GET": PER_CONVERSATION},
}

HTTP_METHODS = ("get", "post", "put", "patch", "delete")


def api_routes():
    """{route: set of HTTP methods its view answers}, read from the URL configuration."""
    def walk(patterns, prefix=""):
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                yield from walk(pattern.url_patterns, prefix + str(pattern.pattern))
            else:
                yield prefix + str(pattern.pattern), pattern.callback

    routes = {}
    for route, callback in walk(get_resolver().url_patterns):
        if not route.startswith("api/"):
            continue
        view = getattr(callback, "view_class", None) or getattr(callback, "cls", None)
        if view is None:  # a plain function view such as /api/health/
            routes[route] = {"GET"}
            continue
        allowed = set(getattr(view, "http_method_names", HTTP_METHODS))
        routes[route] = {m.upper() for m in HTTP_METHODS if m in allowed and hasattr(view, m)}
    return routes


def concrete(route):
    """A callable URL: every id points at a row that does not exist."""
    return ("/" + route.replace("<int:pk>", "999999").replace("<int:item_pk>", "999999")
            .replace("<int:product_id>", "999999").replace("<int:attachment_id>", "999999")
            .replace("<uuid:pk>", str(uuid.uuid4())))


class RoleSeparationTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = {role: make_user(role) for role in ROLES if role != GUEST}

    def setUp(self):
        cache.clear()  # login, register and chat starts are rate limited

    def client_as(self, role):
        client = APIClient()
        if role != GUEST:
            client.force_authenticate(self.users[role])
        return client

    def test_every_api_route_has_an_access_rule(self):
        routes = api_routes()
        missing = sorted(set(routes) - set(ACCESS))
        self.assertEqual(missing, [], "new routes need an entry in ACCESS: decide which roles may use them")
        stale = sorted(set(ACCESS) - set(routes))
        self.assertEqual(stale, [], "ACCESS lists routes that no longer exist")
        for route, methods in routes.items():
            self.assertEqual(set(ACCESS[route]), methods, f"{route}: methods in ACCESS do not match the view")

    def test_every_route_refuses_the_wrong_roles(self):
        problems = []
        for route, rules in ACCESS.items():
            url = concrete(route)
            for method, allowed in rules.items():
                for role in ROLES:
                    status = getattr(self.client_as(role), method.lower())(url, {}, format="json").status_code
                    if allowed == PER_CONVERSATION:
                        expected = "404"
                        ok = status == 404
                    elif role in allowed:
                        expected = "allowed"
                        ok = status not in (401, 403)
                    else:
                        expected = "401" if role == GUEST else "403"
                        ok = status == int(expected)
                    if not ok:
                        problems.append(f"{method} {route} as {role}: got {status}, expected {expected}")
        self.assertEqual(problems, [])

    def test_staff_roles_cannot_be_chosen_at_registration(self):
        response = self.client.post(reverse("register"), {
            "name": "Mallory", "email": "mallory@example.com", "password": "Str0ng-Pass!2026",
            "taxId": "12345678901", "homeAddress": "Some street 1, İstanbul", "role": "sales_manager",
        }, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["user"]["role"], CUSTOMER)


class OwnershipTests(APITestCase):
    """Right role, wrong owner: still no access, and the answer does not reveal that the data exists."""

    def setUp(self):
        self.owner, self.other = make_user(), make_user()
        product = make_product(stock=5)
        cart = Cart.objects.create(user=self.owner)
        add_to_cart(cart, product, 1)
        self.order = place_order(self.owner, cart)
        self.item = self.order.items.get()
        self.comment = Comment.objects.create(user=self.owner, product=product, text="Mine")
        self.client.force_authenticate(self.other)

    def test_another_customers_order_and_invoice_are_not_found(self):
        for name in ("customer-order-detail", "customer-invoice", "customer-invoice-pdf"):
            self.assertEqual(self.client.get(reverse(name, args=[self.order.pk])).status_code, 404, name)
        self.assertNotIn(self.order.pk, [o["id"] for o in self.client.get(reverse("customer-order-list")).data])

    def test_another_customers_order_cannot_be_cancelled_or_refunded(self):
        self.assertEqual(self.client.post(reverse("customer-order-cancel", args=[self.order.pk])).status_code, 404)
        advance_status(self.order)
        advance_status(self.order)  # delivered: now refundable by its owner only
        url = reverse("customer-refund-request", args=[self.order.pk, self.item.pk])
        self.assertEqual(self.client.post(url, {"reason": "not mine"}, format="json").status_code, 404)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "delivered")
        self.assertFalse(hasattr(self.item, "refund") and self.item.refund)

    def test_another_customers_comment_cannot_be_edited(self):
        response = self.client.patch(reverse("own-comment", args=[self.comment.pk]), {"text": "hacked"}, format="json")
        self.assertEqual(response.status_code, 404)
        self.comment.refresh_from_db()
        self.assertEqual(self.comment.text, "Mine")

    def test_chat_is_private_to_its_customer_and_the_agent_who_claimed_it(self):
        chat, _ = start_conversation(self.owner, "Where is my order?")
        agent, other_agent = make_user(SUPPORT), make_user(SUPPORT)
        claim_conversation(chat, agent)
        detail = reverse("chat-detail", args=[chat.pk])

        self.assertEqual(self.client.get(detail).status_code, 404)  # another customer
        intruder = APIClient()
        intruder.force_authenticate(other_agent)
        for url in (detail, reverse("chat-context", args=[chat.pk])):
            self.assertEqual(intruder.get(url).status_code, 404, url)  # another agent
        self.assertEqual(intruder.post(reverse("chat-close", args=[chat.pk])).status_code, 404)

        for user in (self.owner, agent):  # the two people in the chat
            allowed = APIClient()
            allowed.force_authenticate(user)
            self.assertEqual(allowed.get(detail).status_code, 200)

    def test_guest_chat_needs_its_secret_token(self):
        chat, token = start_conversation(None, "Hi", "Visitor")
        detail = reverse("chat-detail", args=[chat.pk])
        guest = APIClient()
        self.assertEqual(guest.get(detail).status_code, 404)
        self.assertEqual(guest.get(detail, HTTP_X_CHAT_TOKEN="wrong-token").status_code, 404)
        self.assertEqual(guest.get(detail, HTTP_X_CHAT_TOKEN=token).status_code, 200)
