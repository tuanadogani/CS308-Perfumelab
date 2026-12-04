import logging
from functools import partial

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from orders.invoices import seal_and_email
from orders.services import cancel_order, place_order
from wishlist.models import Notification

from . import bank
from .models import CancellationRefund, Payment, PaymentRefund

log = logging.getLogger(__name__)


def checkout(user, cart, card, card_number, shipping_address=None):
    """Pay and place the order as one unit (req 4).

    The order, stock change and payment all happen in one transaction: if the bank
    declines, nothing is kept and the cart stays as it was. The invoice email goes out
    only after the transaction has committed.
    """
    if card is None or card.user_id != user.pk or not card.matches(card_number):
        raise bank.PaymentDeclined("Card details do not match the saved card.")
    today = timezone.localdate()
    if (card.expiry_year, card.expiry_month) < (today.year, today.month):
        raise bank.PaymentDeclined("The card has expired.")
    with transaction.atomic():
        order = place_order(user, cart, card=card, shipping_address=shipping_address)
        txn = bank.charge(card_number, order.total)
        Payment.objects.create(order=order, card=card, amount=order.total, transaction_id=txn)
        transaction.on_commit(lambda: _send_invoice(order))
    return order


def _send_invoice(order):
    try:
        seal_and_email(order.invoice)
    except Exception:  # the order is already paid; a mail problem must not undo it
        log.exception("Invoice email failed for order %s", order.pk)


@transaction.atomic
def refund_payment(refund):
    """Refund a locked request; decide_refund owns lifecycle/permission checks.

    Lock the original payment to serialize partial refunds and cap the cumulative
    amount. A saved confirmation is returned without calling the bank again.
    """
    try:
        payment = Payment.objects.select_for_update().get(order_id=refund.order_item.order_id)
    except Payment.DoesNotExist:
        raise ValidationError("The order has no recorded payment to refund.")
    existing = PaymentRefund.objects.filter(refund_request=refund).first()
    if existing:
        return existing
    refunded = payment.refunds.aggregate(total=Sum("amount"))["total"] or 0
    if refund.amount < 0 or refunded + refund.amount > payment.amount:
        raise ValidationError("The refund would exceed the original payment amount.")
    transaction_id = bank.refund(
        payment.transaction_id, refund.amount, idempotency_key=f"refund-request-{refund.pk}"
    )
    return PaymentRefund.objects.create(
        refund_request=refund, payment=payment, amount=refund.amount, transaction_id=transaction_id
    )


@transaction.atomic
def cancel_and_refund(order):
    """Customer cancels a 'processing' order: stock goes back and the payment is refunded (req 14).

    One transaction: if the bank refuses the refund, the cancellation is undone too, so an
    order can never end up cancelled while the customer's money is still kept.
    Returns (order, refund); refund is None for an order that has no recorded payment.
    """
    order = cancel_order(order)  # locks the order, checks it is 'processing', restocks
    payment = Payment.objects.select_for_update().filter(order=order).first()
    if payment is None:
        return order, None
    already = payment.refunds.aggregate(total=Sum("amount"))["total"] or 0
    amount = payment.amount - already
    transaction_id = bank.refund(
        payment.transaction_id, amount, idempotency_key=f"cancel-order-{order.pk}"
    )
    refund = CancellationRefund.objects.create(payment=payment, amount=amount, transaction_id=transaction_id)
    message = f"Your order #{order.pk} was cancelled. {amount:.2f} TL was refunded to your card."
    Notification.objects.create(user_id=order.user_id, message=message)
    body = (
        f"Your order #{order.pk} was cancelled.\n\n"
        f"Refunded amount: {amount:.2f} TL\n"
        f"Refunded to: card ending {order.card_last4 or '----'}\n"
        f"Refund reference: {transaction_id}\n\n"
        f"{settings.STORE_NAME}\n"
    )
    transaction.on_commit(partial(_send_cancellation_email, order.user.email, body, order.pk), robust=True)
    return order, refund


def _send_cancellation_email(recipient, body, order_id):
    """Email is best effort; the committed cancellation and refund must survive SMTP failures."""
    try:
        send_mail(f"{settings.STORE_NAME}: your order was cancelled", body, None, [recipient])
    except Exception:
        log.exception("Cancellation email failed for order %s", order_id)
