"""Pushes chat changes to the open WebSockets, after the database transaction commits."""
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from .payloads import message_payload, summary_payload

logger = logging.getLogger(__name__)

AGENTS_GROUP = "chat.agents"


def conversation_group(pk):
    return f"chat.conversation.{pk}"


def _send(group, event):
    def send():
        try:
            async_to_sync(get_channel_layer().group_send)(group, {"type": "chat.event", "event": event})
        except Exception:
            # The change is already saved; clients catch up from the database when they reload.
            logger.exception("Could not push a chat event")
    transaction.on_commit(send)


def message_sent(message):
    _send(conversation_group(message.conversation_id), {"type": "message", "message": message_payload(message)})
    queue_changed()


def conversation_changed(conversation):
    _send(conversation_group(conversation.pk), {"type": "conversation", "conversation": summary_payload(conversation)})
    queue_changed()


def queue_changed():
    """Tells agents to reload their list. It carries no chat content, so every agent may get it."""
    _send(AGENTS_GROUP, {"type": "queue"})
