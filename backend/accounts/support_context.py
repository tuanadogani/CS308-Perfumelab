"""SCRUM-71: customer context for the agent assigned to a support conversation.

Integration contract for SCRUM-65: pass a Conversation loaded by the server, with
customer_id (None for guests) and assigned_agent_id. Never construct it from request
data. The future conversation endpoint must authenticate the agent and load the
conversation before calling this service. No unrestricted customer-ID route exists.
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch
from rest_framework import serializers

from cart.models import CartItem
from cart.serializers import cart_payload
from orders.models import Order, OrderItem
from wishlist.models import WishlistItem

from .models import Role


class _CustomerSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    email = serializers.EmailField()
    homeAddress = serializers.CharField(source="home_address")


class _OrderItemSerializer(serializers.Serializer):
    productId = serializers.IntegerField(source="product_id")
    productName = serializers.CharField(source="product.name")
    quantity = serializers.IntegerField()
    unitPrice = serializers.DecimalField(source="unit_price", max_digits=10, decimal_places=2)
    lineTotal = serializers.DecimalField(source="line_total", max_digits=12, decimal_places=2)


class _OrderSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    status = serializers.CharField()
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    createdAt = serializers.DateTimeField(source="created_at")
    deliveredAt = serializers.DateTimeField(source="delivered_at", allow_null=True)
    shippingAddress = serializers.CharField(source="shipping_address")
    items = _OrderItemSerializer(many=True)


class _WishlistSerializer(serializers.Serializer):
    productId = serializers.IntegerField(source="product_id")
    name = serializers.CharField(source="product.name")
    brand = serializers.CharField(source="product.brand.name")
    price = serializers.DecimalField(source="product.price", max_digits=10, decimal_places=2)
    stock = serializers.IntegerField(source="product.stock")
    active = serializers.BooleanField(source="product.active")


def get_support_customer_context(*, agent, conversation, request=None):
    """Read-only context; reject every actor except the assigned support agent.

    Guests have no linked account context. For members, only support-relevant
    fields are returned: no tax ID, password, card data, payment reference or cost.
    request is optional and is used only to build absolute cart image URLs.
    """
    if (not getattr(agent, "is_authenticated", False)
            or not getattr(agent, "is_active", False)
            or getattr(agent, "role", None) != Role.SUPPORT_AGENT
            or agent.pk is None):
        raise PermissionDenied("Only support agents can read customer context.")
    if conversation.assigned_agent_id != agent.pk:
        raise PermissionDenied("This conversation is not assigned to you.")

    if conversation.customer_id is None:
        return {
            "isGuest": True, "customer": None, "orders": [], "wishlist": [],
            "cart": {"items": [], "itemCount": 0, "total": "0.00"},
        }

    customer = get_user_model().objects.filter(
        pk=conversation.customer_id, role=Role.CUSTOMER,
    ).only("id", "name", "email", "home_address").first()
    if customer is None:
        raise PermissionDenied("This conversation has no valid linked customer.")

    orders = Order.objects.filter(user_id=customer.pk).order_by("-created_at", "-pk").prefetch_related(
        Prefetch("items", queryset=OrderItem.objects.select_related("product").order_by("pk")),
    )
    # Read existing cart lines directly: viewing context must not create a cart,
    # clamp quantities or otherwise change the customer's data.
    lines = list(CartItem.objects.filter(cart__user_id=customer.pk)
                 .select_related("product__brand").order_by("pk"))
    wishlist = WishlistItem.objects.filter(user_id=customer.pk).select_related(
        "product__brand",
    ).order_by("-added_at", "-pk")
    return {
        "isGuest": False,
        "customer": _CustomerSerializer(customer).data,
        "orders": _OrderSerializer(orders, many=True).data,
        "cart": cart_payload(lines, {"request": request}),
        "wishlist": _WishlistSerializer(wishlist, many=True).data,
    }
