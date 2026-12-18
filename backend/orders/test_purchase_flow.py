"""End-to-end purchase flow through the HTTP API (SCRUM-85, req 4).

A shopper browses as a guest, fills a guest cart (kept in the browser), registers and logs
in with real JWT tokens, merges the guest cart into the account, pays with a card and gets
the invoice on screen, as a PDF and by email - every step the way the frontend calls it.
"""
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APITestCase

from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product
from catalog.models import Product
from orders.models import Order, OrderStatus
from payments.models import CreditCard, Payment

PASSWORD = "Str0ng-Pass!2026"
CARD = {"cardNumber": "4242 4242 4242 4242", "holderName": "Ayşe Yılmaz",
        "expiryMonth": 12, "expiryYear": 2030, "cvv": "123"}
DECLINED_CARD = {**CARD, "cardNumber": "4000 0000 0000 0002"}  # the mock bank declines ...0002


class PurchaseFlowTests(APITestCase):
    def setUp(self):
        cache.clear()  # login/register are rate limited; start every test with a clean slate
        self.bleu = make_product(name="Bleu Intense", price="1200.00", stock=5)
        self.rose = make_product(name="Rose Noir", price="800.00", stock=3)
        self.sold_out = make_product(name="Oud Royal", price="2500.00", stock=0)

    # -- helpers: one per screen of the shop -------------------------------------------------
    def browse_as_guest(self):
        self.client.credentials()  # no token: a guest
        response = self.client.get(reverse("product-list"))
        self.assertEqual(response.status_code, 200)
        return {p["name"]: p for p in response.data}

    def register_and_login(self, email="ayse@example.com"):
        self.client.credentials()
        response = self.client.post(reverse("register"), {
            "name": "Ayşe Yılmaz", "email": email, "password": PASSWORD,
            "taxId": "12345678901", "homeAddress": "Çırağan Cd. No:5, Beşiktaş, İstanbul",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["user"]["role"], "customer")
        return self.login(email)

    def login(self, email):
        response = self.client.post(reverse("login"), {"email": email, "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        return response.data

    def pay(self, card=CARD):
        with self.captureOnCommitCallbacks(execute=True):  # the invoice email goes out after commit
            return self.client.post(reverse("checkout"), card, format="json")

    # -- the full journey --------------------------------------------------------------------
    def test_guest_cart_login_checkout_invoice(self):
        # 1. A guest browses the shop: stock is shown, sold-out perfumes are still listed (req 3, 7).
        shop = self.browse_as_guest()
        self.assertEqual(shop["Bleu Intense"]["stock"], 5)
        self.assertFalse(shop["Oud Royal"]["inStock"])

        # 2. The guest fills a cart (kept in the browser) but must log in before paying (req 4).
        guest_cart = [{"productId": shop["Bleu Intense"]["id"], "quantity": 2},
                      {"productId": shop["Rose Noir"]["id"], "quantity": 1}]
        self.assertEqual(self.client.post(reverse("checkout"), CARD, format="json").status_code, 401)

        # 3. Register, then log in with email + password: real JWT tokens, no shortcuts.
        self.register_and_login()
        me = self.client.get(reverse("me")).data
        self.assertEqual(me["name"], "Ayşe Yılmaz")

        # 4. Right after login the guest cart is merged into the account: nothing is lost (req 4).
        merged = self.client.post(reverse("cart-merge"), {"items": guest_cart}, format="json")
        self.assertEqual(merged.status_code, 200)
        self.assertEqual(merged.data["skipped"], [])
        self.assertEqual({l["productId"]: l["quantity"] for l in merged.data["items"]},
                         {self.bleu.pk: 2, self.rose.pk: 1})
        self.assertEqual(merged.data["total"], "3200.00")  # 2 x 1200 + 800

        # 5. Pay. The mock bank confirms and the invoice comes back for the "thank you" screen.
        mail.outbox.clear()
        paid = self.pay()
        self.assertEqual(paid.status_code, 201, paid.data)
        order_id = paid.data["order"]["id"]
        self.assertEqual(paid.data["order"]["status"], OrderStatus.PROCESSING)
        self.assertEqual(paid.data["order"]["total"], "3200.00")
        self.assertTrue(paid.data["invoice"]["number"].startswith("INV-"))
        self.assertTrue(paid.data["transactionId"].startswith("TXN-"))
        self.assertEqual(paid.data["cardLast4"], "4242")

        # 6. The invoice is shown on screen and downloadable as a PDF (req 4).
        invoice = self.client.get(reverse("customer-invoice", args=[order_id])).data
        self.assertEqual(invoice["number"], paid.data["invoice"]["number"])
        self.assertEqual(invoice["total"], "3200.00")
        self.assertEqual(invoice["customerName"], "Ayşe Yılmaz")
        self.assertEqual(len(invoice["items"]), 2)
        pdf = self.client.get(reverse("customer-invoice-pdf", args=[order_id]), {"download": 1})
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertIn("attachment", pdf["Content-Disposition"])

        # 7. ... and a PDF copy is emailed to the customer (req 4).
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["ayse@example.com"])
        name, content, mimetype = mail.outbox[0].attachments[0]
        self.assertEqual((name, mimetype), (f"{invoice['number']}.pdf", "application/pdf"))
        self.assertTrue(content.startswith(b"%PDF"))

        # 8. Afterwards: stock went down, the cart is empty, the order is in the history and
        #    the order went to delivery processing (req 3).
        self.bleu.refresh_from_db()
        self.rose.refresh_from_db()
        self.assertEqual((self.bleu.stock, self.rose.stock), (3, 2))
        self.assertEqual(self.client.get(reverse("cart")).data["items"], [])
        history = self.client.get(reverse("customer-order-list")).data
        self.assertEqual([o["id"] for o in history], [order_id])
        self.assertEqual(Order.objects.get(pk=order_id).items.filter(delivery__completed=False).count(), 2)

        # 9. Only the last 4 digits of the card are kept (req 15, 17).
        cards = self.client.get(reverse("saved-cards")).data
        self.assertEqual([c["last4"] for c in cards], ["4242"])
        self.assertNotIn("4242424242424242", str(cards))
        self.assertNotIn("4242424242424242", CreditCard.objects.get().number_hash)

    def test_merge_adds_to_cart_saved_on_the_account_and_skips_sold_out(self):
        # The customer already left something in their account cart in an earlier visit.
        user = get_user_model().objects.create_user(
            "returning@example.com", PASSWORD, name="Returning Customer", home_address="Kadıköy, İstanbul")
        add_to_cart(Cart.objects.create(user=user), self.bleu, 1)

        guest_cart = [{"productId": self.bleu.pk, "quantity": 2},       # 1 + 2 = 3
                      {"productId": self.sold_out.pk, "quantity": 1},   # sold out: skipped
                      {"productId": self.rose.pk, "quantity": 9}]       # capped at the stock of 3
        self.login("returning@example.com")
        merged = self.client.post(reverse("cart-merge"), {"items": guest_cart}, format="json").data
        self.assertEqual({l["productId"]: l["quantity"] for l in merged["items"]},
                         {self.bleu.pk: 3, self.rose.pk: 3})
        self.assertEqual(merged["skipped"], [self.sold_out.pk])
        self.assertEqual(merged["adjusted"], [{"productId": self.rose.pk, "requested": 9, "added": 3}])

        paid = self.pay()
        self.assertEqual(paid.status_code, 201, paid.data)
        self.assertEqual(paid.data["order"]["total"], "6000.00")  # 3 x 1200 + 3 x 800

    def test_declined_card_keeps_everything_then_a_good_card_succeeds(self):
        self.register_and_login()
        self.client.post(reverse("cart-merge"), {"items": [{"productId": self.bleu.pk, "quantity": 1}]},
                         format="json")
        mail.outbox.clear()

        declined = self.pay(DECLINED_CARD)
        self.assertEqual(declined.status_code, 402)
        self.bleu.refresh_from_db()
        self.assertEqual(self.bleu.stock, 5)                                   # stock untouched
        self.assertEqual(len(self.client.get(reverse("cart")).data["items"]), 1)  # cart kept
        self.assertEqual((Order.objects.count(), Payment.objects.count(), len(mail.outbox)), (0, 0, 0))
        self.assertEqual(self.client.get(reverse("saved-cards")).data, [])     # declined card not saved

        paid = self.pay()
        self.assertEqual(paid.status_code, 201)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_product_bought_out_while_in_the_cart_blocks_checkout_with_a_clear_message(self):
        self.register_and_login()
        self.client.post(reverse("cart-merge"), {"items": [{"productId": self.rose.pk, "quantity": 2}]},
                         format="json")
        Product.objects.filter(pk=self.rose.pk).update(stock=1)  # someone else bought them meanwhile

        response = self.pay()
        self.assertEqual(response.status_code, 400)
        self.assertIn("Not enough stock", response.data["message"])
        self.assertEqual(Order.objects.count(), 0)
