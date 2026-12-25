"""Deleting an account without errors and without damaging the shop's records.

user.delete() fails for a customer who has ordered: orders, invoices and payments are PROTECTed,
because the sales reports and invoices need them (req 11). delete_account() therefore

- removes the account completely when it has no orders
- otherwise removes the personal data and keeps an empty "Deleted user" behind the orders
- with purge=True removes the orders too (test accounts only: it changes the revenue)
"""
from django.contrib.auth import get_user_model
from django.db import transaction

from cart.models import Cart
from chat.models import Conversation
from chat.services import release_agent_chats
from orders.models import Invoice, Order
from payments.models import CancellationRefund, CreditCard, Payment, PaymentRefund
from refunds.models import RefundRequest
from reviews.models import Comment, Rating
from wishlist.models import Notification, WishlistItem

DELETED, ANONYMIZED = "deleted", "anonymized"


def delete_order_history(user):
    """Remove a customer's orders and everything that protects them. Returns the number of orders."""
    orders = Order.objects.filter(user=user)
    count = orders.count()
    # Protected relations first, children before parents.
    PaymentRefund.objects.filter(payment__order__in=orders).delete()
    CancellationRefund.objects.filter(payment__order__in=orders).delete()
    RefundRequest.objects.filter(order_item__order__in=orders).delete()
    Payment.objects.filter(order__in=orders).delete()
    Invoice.objects.filter(order__in=orders).delete()
    orders.delete()  # order lines and deliveries cascade
    return count


@transaction.atomic
def delete_account(user, purge=False):
    """Returns DELETED or ANONYMIZED. All or nothing: an error leaves the account untouched."""
    # The lock makes a checkout running at the same moment wait, so no order appears halfway.
    user = get_user_model().objects.select_for_update().get(pk=user.pk)
    release_agent_chats(user)
    if purge:
        delete_order_history(user)
    if not Order.objects.filter(user=user).exists():
        user.delete()  # cart, cards, wishlist, reviews, notifications and chats cascade
        return DELETED

    for model, owner in ((Cart, "user"), (CreditCard, "user"), (WishlistItem, "user"), (Notification, "user"),
                         (Rating, "user"), (Comment, "user"), (Conversation, "customer")):
        model.objects.filter(**{owner: user}).delete()
    user.email = f"deleted-{user.pk}@deleted.invalid"  # frees the address for a new registration
    user.name = "Deleted user"
    user.first_name = user.last_name = user.tax_id = user.home_address = ""
    user.is_active = user.is_staff = user.is_superuser = False  # inactive: open sessions stop working
    user.set_unusable_password()
    user.save()
    return ANONYMIZED
