"""JSON shapes of the chat, the same over HTTP and WebSocket. Mirrored in frontend/src/api/chatApi.js."""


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
