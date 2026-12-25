"""Checkout edge cases, concurrent orders, SMTP delivery and the invoice PDF.

Fills gaps not covered by the other suites:
  - a cart where only ONE line is sold out is rejected as a whole, and nothing is emailed
  - paying again after a successful checkout finds an empty cart (no second charge/email)
  - two buyers whose carts hold the same products in opposite order do not deadlock
  - every parallel buyer gets exactly one invoice email, for their own order
  - the buyer who loses the race for the last bottle gets no email
  - the invoice really travels over SMTP (a local SMTP server, not a mocked smtplib)
  - a price change after purchase does not change the invoice PDF or break its hash
"""
import email
import hashlib
import io
import socketserver
import threading

from django.core import mail
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from pypdf import PdfReader
from rest_framework.test import APITestCase

from cart.models import Cart
from cart.services import add_to_cart
from catalog.factories import make_product, make_user
from catalog.models import Product
from orders.invoices import render_invoice_pdf, seal_and_email
from orders.models import Invoice, Order
from orders.services import place_order
from payments.models import Payment
from payments import test_concurrency as helpers  # module import: keeps its tests from running twice

CARD = {"cardNumber": "4242 4242 4242 4242", "holderName": "Ada Lovelace",
        "expiryMonth": 12, "expiryYear": 2030, "cvv": "123"}


def pdf_text(pdf_bytes):
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf_bytes)).pages)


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


# ------------------------------------------------------ real SMTP round trip

class _SmtpHandler(socketserver.StreamRequestHandler):
    """Just enough SMTP for smtplib: EHLO, MAIL, RCPT, DATA, QUIT."""

    def reply(self, text):
        self.wfile.write(text.encode() + b"\r\n")

    def handle(self):
        envelope = {"from": None, "to": [], "data": b""}
        self.reply("220 localhost test SMTP")
        while line := self.rfile.readline():
            command = line.decode().strip()
            verb = command.split(" ", 1)[0].upper()
            if verb == "MAIL":
                envelope["from"] = command.split(":", 1)[1].strip(" <>")
            elif verb == "RCPT":
                envelope["to"].append(command.split(":", 1)[1].strip(" <>"))
            elif verb == "DATA":
                self.reply("354 end with <CRLF>.<CRLF>")
                body = []
                while (data := self.rfile.readline()) != b".\r\n":
                    body.append(data[1:] if data.startswith(b"..") else data)  # undo dot-stuffing
                envelope["data"] = b"".join(body)
                self.server.received.append(envelope)
                envelope = {"from": None, "to": [], "data": b""}
            elif verb == "QUIT":
                self.reply("221 bye")
                return
            self.reply("250 OK")


class SmtpRoundTripTests(TestCase):
    def setUp(self):
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _SmtpHandler)
        self.server.daemon_threads = True
        self.server.received = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

        self.user = make_user(name="Ada Lovelace")
        cart = Cart.objects.create(user=self.user)
        add_to_cart(cart, make_product(price="1200.00", stock=5), 2)
        self.invoice = place_order(self.user, cart).invoice

    def test_invoice_is_delivered_over_a_real_smtp_connection(self):
        port = self.server.server_address[1]
        with override_settings(
            EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
            EMAIL_HOST="127.0.0.1", EMAIL_PORT=port, EMAIL_USE_TLS=False, EMAIL_USE_SSL=False,
            EMAIL_HOST_USER="", EMAIL_HOST_PASSWORD="", EMAIL_TIMEOUT=5,
            DEFAULT_FROM_EMAIL="shop@perfumelab.test",
        ):
            sent_pdf = seal_and_email(self.invoice)

        self.assertEqual(len(self.server.received), 1)
        envelope = self.server.received[0]
        self.assertEqual(envelope["from"], "shop@perfumelab.test")
        self.assertEqual(envelope["to"], [self.user.email])

        message = email.message_from_bytes(envelope["data"])
        pdfs = [p for p in message.walk() if p.get_content_type() == "application/pdf"]
        self.assertEqual(len(pdfs), 1)
        received_pdf = pdfs[0].get_payload(decode=True)
        self.assertEqual(received_pdf, sent_pdf)  # byte-for-byte, nothing lost in transit
        self.assertIn("2400.00 TL", pdf_text(received_pdf))


# --------------------------------------------------------------- invoice PDF

class InvoicePdfStabilityTests(TestCase):
    def test_price_change_after_purchase_does_not_change_the_invoice(self):
        user = make_user()
        product = make_product(price="1200.00", stock=5)
        cart = Cart.objects.create(user=user)
        add_to_cart(cart, product, 1)
        invoice = place_order(user, cart).invoice
        seal_and_email(invoice)
        invoice.refresh_from_db()

        Product.objects.filter(pk=product.pk).update(price="999.00", base_price="999.00")
        pdf = render_invoice_pdf(invoice)

        self.assertEqual(hashlib.sha256(pdf).hexdigest(), invoice.pdf_sha256)
        text = pdf_text(pdf)
        self.assertIn("1200.00 TL", text)
        self.assertNotIn("999.00", text)
