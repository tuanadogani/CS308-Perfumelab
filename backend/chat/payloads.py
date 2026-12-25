"""JSON shapes of the chat, the same over HTTP and WebSocket. Mirrored in frontend/src/api/chatApi.js."""
from django.db.models import OuterRef, Subquery

from .models import Message


def message_payload(message):
    attachment = getattr(message, "attachment", None)
    return {
        "id": message.pk,
        "from": message.sender_role,
        "text": message.text,
        "sentAt": message.sent_at.isoformat(),
        "attachment": attachment and {
            "id": attachment.pk, "name": attachment.name, "type": attachment.content_type, "size": attachment.size,
        },
    }


def summary_payload(conversation):
    """Without messages. Only the customer's name: the rest needs a claim (customer context API)."""
    agent, customer = conversation.assigned_agent, conversation.customer
    return {
        "id": str(conversation.pk),
        "status": conversation.status,
        "createdAt": conversation.created_at.isoformat(),
        "updatedAt": conversation.updated_at.isoformat(),
        "agent": agent and {"id": agent.pk, "name": agent.name or "Support advisor"},
        "customer": customer and {"id": customer.pk, "name": customer.name or "Customer"},
        "guestLabel": conversation.guest_label or None,
    }


def conversation_payload(conversation):
    messages = conversation.messages.select_related("attachment")
    return {**summary_payload(conversation), "messages": [message_payload(m) for m in messages]}


def list_payload(conversations):
    """Summaries plus the last message as a preview; two queries however long the list is."""
    last = Message.objects.filter(conversation=OuterRef("pk")).exclude(sender_role=Message.Sender.SYSTEM).order_by("-pk")
    rows = list(conversations.select_related("customer", "assigned_agent")
                .annotate(last_message_id=Subquery(last.values("pk")[:1])))
    messages = Message.objects.select_related("attachment").in_bulk([c.last_message_id for c in rows if c.last_message_id])
    return [
        {**summary_payload(c), "lastMessage": message_payload(messages[c.last_message_id]) if c.last_message_id else None}
        for c in rows
    ]
