from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.validators import MaxLengthValidator
from django.db import models
from django.db.models.functions import Lower

from .fields import EncryptedTextField


class UserManager(BaseUserManager):
    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email):
        return super().normalize_email(email).strip().lower()

    def get_by_natural_key(self, email):
        return self.get(email__iexact=email.strip())

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("E-posta adresi zorunludur.")
        user = self.model(email=self.normalize_email(email), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True or extra_fields.get("is_superuser") is not True:
            raise ValueError("Süper kullanıcı yetkileri zorunludur.")
        return self.create_user(email, password, **extra_fields)


class Role(models.TextChoices):
    # Values match frontend/src/constants/roles.js exactly.
    CUSTOMER = "customer", "Customer"
    SALES_MANAGER = "sales_manager", "Sales Manager"
    PRODUCT_MANAGER = "product_manager", "Product Manager"
    SUPPORT_AGENT = "support_agent", "Support Agent"


class User(AbstractUser):
    username = None
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=150, blank=True)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CUSTOMER)
    # Stored encrypted (accounts/fields.py); still reads as normal text in Python.
    tax_id = EncryptedTextField(blank=True, validators=[MaxLengthValidator(20)])
    home_address = EncryptedTextField(blank=True)  # encrypted at rest like tax_id (req 17)
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = UserManager()

    class Meta:
        constraints = [models.UniqueConstraint(Lower("email"), name="unique_user_email_lower")]

    def save(self, *args, **kwargs):
        self.email = UserManager.normalize_email(self.email)
        super().save(*args, **kwargs)
