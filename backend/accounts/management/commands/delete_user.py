"""Delete an account safely (see accounts/deletion.py).

    python manage.py delete_user ada@x.com            # asks first; keeps orders, without personal data
    python manage.py delete_user test@x.com --purge   # removes the orders too (test accounts)

--yes skips the question.
"""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from accounts.deletion import DELETED, delete_account
from orders.models import Order


class Command(BaseCommand):
    help = "Delete an account; orders are kept without personal data unless --purge is given."

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("--purge", action="store_true", help="also delete orders, invoices and payments")
        parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")

    def handle(self, email, purge, yes, **options):
        user = get_user_model().objects.filter(email__iexact=email.strip()).first()
        if user is None:
            raise CommandError(f"No user with email {email}.")
        orders = Order.objects.filter(user=user).count()
        if not yes:
            fate = "deleted too" if purge else "kept without personal data"
            # The host shows whether this is the local or the shared team database.
            self.stdout.write(f"Database: {settings.DATABASES['default']['HOST']}\n"
                              f"{user.email} ({user.get_role_display()}), {orders} orders will be {fate}.")
            if input("This cannot be undone. Type 'yes' to continue: ").strip().lower() != "yes":
                raise CommandError("Cancelled.")
        if delete_account(user, purge=purge) == DELETED:
            message = f"Deleted {email}" + (f" and {orders} orders." if orders else ".")
        else:
            message = f"Removed the personal data of {email}; {orders} orders were kept."
        self.stdout.write(self.style.SUCCESS(message))
