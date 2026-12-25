"""Chat rules (req 13). HTTP views and WebSocket consumers both go through these functions.

Each change locks the conversation row, so two agents cannot claim the same chat and no
message can slip in after the chat was closed (req 18).
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import events
from .access import new_guest_token
from .attachments import check_upload, clean_name, storage_name
from .models import Attachment, Conversation, Message

Status = Conversation.Status
Sender = Message.Sender

MAX_TEXT_LENGTH = 4000


class AlreadyClaimed(Exception):
    """Another agent took the conversation first."""


def _lock(conversation):
    return Conversation.objects.select_for_update().get(pk=conversation.pk)


def _clean_text(text):
    text = text.strip()
    if len(text) > MAX_TEXT_LENGTH:
        raise ValidationError(f"Messages can have at most {MAX_TEXT_LENGTH} characters.")
    if "\x00" in text:
        raise ValidationError("The message contains an invalid character.")
    return text


@transaction.atomic
def start_conversation(customer=None, text="", guest_label=""):
    """(conversation, guest_token), with an optional first message.

    A customer who already has an open chat gets that one back.
    """
    conversation, token = _open_conversation(customer, guest_label)
    if text:
        send_message(conversation, Sender.CUSTOMER, text, user=customer)
    return conversation, token


def _open_conversation(customer, guest_label):
    if customer is None:
        token, token_hash = new_guest_token()
        chat = Conversation(guest_token_hash=token_hash)
        chat.guest_label = guest_label or f"Guest {chat.id.hex[:6]}"
        chat.save()
        return chat, token
    # Locks the customer, so a double click cannot open two chats.
    get_user_model().objects.select_for_update(no_key=True).get(pk=customer.pk)
    existing = (Conversation.objects.filter(customer=customer).exclude(status=Status.CLOSED)
                .order_by("-created_at").first())
    return existing or Conversation.objects.create(customer=customer), None


@transaction.atomic
def send_message(conversation, side, text="", upload=None, user=None):
    """`side` is Sender.CUSTOMER or Sender.AGENT; `user` is empty for guests."""
    text = _clean_text(text)
    if not text and upload is None:
        raise ValidationError("Write a message or attach a file.")
    content_type = check_upload(upload) if upload is not None else None
    conversation = _lock(conversation)
    if conversation.status == Status.CLOSED:
        raise ValidationError("This chat has ended.")
    message = Message.objects.create(conversation=conversation, sender_role=side, sender=user, text=text)
    if upload is not None:
        attachment = Attachment(
            message=message, name=clean_name(upload.name), content_type=content_type, size=upload.size,
        )
        attachment.file.save(storage_name(content_type), upload, save=False)
        try:
            attachment.save()
        except Exception:
            attachment.file.delete(save=False)  # the row is rolled back, the file would stay
            raise
    conversation.save(update_fields=["updated_at"])
    events.message_sent(message)
    return message


@transaction.atomic
def claim_conversation(conversation, agent):
    conversation = _lock(conversation)
    if conversation.status == Status.ACTIVE and conversation.assigned_agent_id == agent.pk:
        return conversation  # double click
    if conversation.status == Status.CLOSED:
        raise ValidationError("This chat has ended.")
    if conversation.status != Status.WAITING:
        raise AlreadyClaimed
    conversation.status = Status.ACTIVE
    conversation.assigned_agent = agent
    conversation.save(update_fields=["status", "assigned_agent", "updated_at"])
    _system_message(conversation, f"{agent.name or 'An advisor'} joined the chat")
    events.conversation_changed(conversation)
    return conversation


@transaction.atomic
def close_conversation(conversation, side):
    """Ends the chat; the history stays readable. Closing twice is harmless."""
    conversation = _lock(conversation)
    if conversation.status == Status.CLOSED:
        return conversation
    conversation.status = Status.CLOSED
    conversation.closed_at = timezone.now()
    conversation.save(update_fields=["status", "closed_at", "updated_at"])
    _system_message(conversation, "The advisor ended the chat" if side == Sender.AGENT else "The customer ended the chat")
    events.conversation_changed(conversation)
    return conversation


def release_agent_chats(agent):
    """The agent's account is being deleted: put their open chats back in the queue."""
    for conversation in Conversation.objects.select_for_update().filter(assigned_agent=agent, status=Status.ACTIVE):
        conversation.status = Status.WAITING
        conversation.assigned_agent = None
        conversation.save(update_fields=["status", "assigned_agent", "updated_at"])
        _system_message(conversation, "The advisor left. Another advisor will join shortly")
        events.conversation_changed(conversation)


def _system_message(conversation, text):
    events.message_sent(Message.objects.create(conversation=conversation, sender_role=Sender.SYSTEM, text=text))
