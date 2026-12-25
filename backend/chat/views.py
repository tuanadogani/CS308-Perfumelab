"""HTTP side of the live chat (req 13). Live updates and text messages use consumers.py.

Guests send their secret in the X-Chat-Token header; customers and agents use their JWT.
"""
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.models import Role
from accounts.permissions import IsSupportAgent
from accounts.support_context import get_support_customer_context

from .access import find_conversation
from .attachments import MAX_ATTACHMENT_BYTES, MAX_ATTACHMENT_MB
from .models import Attachment, Conversation
from .payloads import conversation_payload, list_payload, message_payload
from .services import AlreadyClaimed, claim_conversation, close_conversation, send_message, start_conversation

CLOSED_CHATS_SHOWN = 50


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
    """POST /api/chat/conversations/ starts a chat; GET is the agent's queue."""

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

    def get(self, request):
        """Waiting chats of everyone (oldest first), then this agent's active and closed ones."""
        chats = Conversation.objects.all()
        # A chat enters the queue with its first message, not when the window is opened.
        waiting = chats.filter(status=Conversation.Status.WAITING, messages__isnull=False).distinct().order_by("created_at")
        mine = chats.filter(assigned_agent=request.user)
        active = mine.filter(status=Conversation.Status.ACTIVE).order_by("-updated_at")
        closed = mine.filter(status=Conversation.Status.CLOSED).order_by("-updated_at")[:CLOSED_CHATS_SHOWN]
        return Response([*list_payload(waiting), *list_payload(active), *list_payload(closed)])


class ConversationDetailView(ChatApiView):
    def get(self, request, pk):
        conversation, _ = self.load(pk)
        return Response(conversation_payload(conversation))


class ConversationClaimView(APIView):
    """POST .../claim/ - 409 when another agent was faster."""

    permission_classes = [IsSupportAgent]

    def post(self, request, pk):
        conversation = get_object_or_404(Conversation, pk=pk)
        try:
            conversation = claim_conversation(conversation, request.user)
        except AlreadyClaimed:
            return Response({"message": "Another agent already took this chat."}, status=409)
        except ValidationError as exc:
            return bad_request(exc)
        return Response(conversation_payload(conversation))


class ConversationCloseView(ChatApiView):
    def post(self, request, pk):
        conversation, side = self.load(pk)
        return Response(conversation_payload(close_conversation(conversation, side)))


class CustomerContextView(ChatApiView):
    """GET .../context/ - profile, orders, cart and wishlist for the agent who claimed the chat."""

    permission_classes = [IsSupportAgent]

    def get(self, request, pk):
        conversation, _ = self.load(pk)
        return Response(get_support_customer_context(agent=request.user, conversation=conversation, request=request))


class UploadSerializer(serializers.Serializer):
    file = serializers.FileField()
    text = serializers.CharField(required=False, allow_blank=True, default="")


class AttachmentUploadView(ChatApiView):
    """POST .../attachments/ multipart {file, text?} - sends a message with a file."""

    parser_classes = [MultiPartParser, FormParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "chat_upload"

    def post(self, request, pk):
        conversation, side = self.load(pk)
        # Refuse far too large bodies before reading them (64 KB for the text and form fields).
        if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_ATTACHMENT_BYTES + 64 * 1024:
            return Response({"message": f"Files must be smaller than {MAX_ATTACHMENT_MB} MB."}, status=413)
        serializer = UploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            message = send_message(
                conversation, side, serializer.validated_data["text"], serializer.validated_data["file"],
                user=request.user if request.user.is_authenticated else None)
        except ValidationError as exc:
            return bad_request(exc)
        return Response(message_payload(message), status=201)


class AttachmentDownloadView(ChatApiView):
    """GET .../attachments/<id>/ - the file, for the two people in the chat only."""

    def get(self, request, pk, attachment_id):
        conversation, _ = self.load(pk)
        attachment = get_object_or_404(Attachment, pk=attachment_id, message__conversation=conversation)
        try:
            content = attachment.file.open("rb")
        except FileNotFoundError:
            raise Http404("The file is no longer available.")
        response = FileResponse(content, as_attachment=True, filename=attachment.name, content_type=attachment.content_type)
        response["Cache-Control"] = "private, no-store"
        return response
