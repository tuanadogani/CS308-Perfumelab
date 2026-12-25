"""HTTP side of the live chat (req 13). Live updates and text messages use consumers.py.

Guests send their secret in the X-Chat-Token header; customers and agents use their JWT.
"""
from django.core.exceptions import ValidationError
from django.http import Http404
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.models import Role
from accounts.permissions import IsSupportAgent

from .access import find_conversation
from .models import Conversation
from .payloads import conversation_payload
from .services import start_conversation


def bad_request(exc):
    return Response({"message": " ".join(exc.messages)}, status=400)


class ChatApiView(APIView):
    """Base for one conversation: 404 unless the caller owns it or claimed it."""

    permission_classes = [AllowAny]  # guests may chat; access is checked per conversation

    def load(self, pk):
        try:
            return find_conversation(pk, self.request.user, self.request.headers.get("X-Chat-Token", ""))
        except Conversation.DoesNotExist:
            raise Http404("Conversation not found.")


class AllowStartOrAgent(AllowAny):
    """POST: guests and customers. GET: support agents."""

    def has_permission(self, request, view):
        if request.method == "GET":
            return IsSupportAgent().has_permission(request, view)
        return not request.user.is_authenticated or request.user.role == Role.CUSTOMER


class StartThrottle(ScopedRateThrottle):
    """Limits only starting chats; agents reload the list all the time."""

    def allow_request(self, request, view):
        return request.method != "POST" or super().allow_request(request, view)


class StartConversationSerializer(serializers.Serializer):
    guestLabel = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=80)
    text = serializers.CharField(required=False, allow_blank=True, default="")


class ConversationListView(APIView):
    """POST /api/chat/conversations/ starts a chat."""

    permission_classes = [AllowStartOrAgent]
    throttle_classes = [StartThrottle]
    throttle_scope = "chat_start"

    def post(self, request):
        """Optional JSON {guestLabel, text}; the customer always comes from the JWT."""
        data = StartConversationSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        customer = request.user if request.user.is_authenticated else None
        try:
            conversation, guest_token = start_conversation(
                customer, data.validated_data["text"], data.validated_data.get("guestLabel") or "")
        except ValidationError as exc:
            return bad_request(exc)
        result = {**conversation_payload(conversation), "context": None}
        if customer:
            result["customer"] = {"id": customer.pk, "name": customer.name, "email": customer.email}
        if guest_token:
            result["guestToken"] = guest_token  # shown only here; the database keeps its hash
        return Response(result, status=201, headers={"Cache-Control": "no-store"})


class ConversationDetailView(ChatApiView):
    def get(self, request, pk):
        conversation, _ = self.load(pk)
        return Response(conversation_payload(conversation))
