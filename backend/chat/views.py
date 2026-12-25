import hashlib
import secrets

from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import Role

from .models import Conversation


class StartConversationSerializer(serializers.Serializer):
    guestLabel = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=80)


class StartConversationView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        user = request.user
        if user.is_authenticated and user.role != Role.CUSTOMER:
            raise PermissionDenied()

        data = StartConversationSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        chat = Conversation()
        customer = None
        token = None
        if user.is_authenticated:
            chat.customer = user
            customer = {"id": user.pk, "name": user.name, "email": user.email}
        else:
            token = secrets.token_urlsafe(32)
            chat.guest_token_hash = hashlib.sha256(token.encode()).hexdigest()
            chat.guest_label = data.validated_data.get("guestLabel") or f"Guest {chat.id.hex[:6]}"
        chat.save()

        result = {
            "id": str(chat.pk),
            "status": chat.status,
            "createdAt": chat.created_at,
            "updatedAt": chat.updated_at,
            "customer": customer,
            "guestLabel": chat.guest_label or None,
            "agent": None,
            "context": None,
            "messages": [],
        }
        if token:
            result["guestToken"] = token
        return Response(result, status=status.HTTP_201_CREATED, headers={"Cache-Control": "no-store"})
