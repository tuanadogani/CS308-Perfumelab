"""Who may open a conversation (req 13, 17). Used by every HTTP endpoint and WebSocket.

- the customer who owns it (JWT), or the guest who holds its secret token
- the support agent who claimed it
Everyone else, including other agents, gets the same "not found" as for a missing id.
"""
import hashlib
import secrets

from accounts.models import Role

from .models import Conversation, Message

Sender = Message.Sender


def new_guest_token():
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def hash_token(token):
    # The token is 256 random bits, so a fast hash is enough (unlike passwords).
    return hashlib.sha256(token.encode()).hexdigest()


def side_of(conversation, user, guest_token=""):
    """Sender.CUSTOMER, Sender.AGENT or None (no access)."""
    role = user.role if user is not None and user.is_authenticated and user.is_active else None
    if role == Role.SUPPORT_AGENT:
        return Sender.AGENT if conversation.assigned_agent_id == user.pk else None
    if role not in (None, Role.CUSTOMER):
        return None
    if conversation.customer_id is not None:
        return Sender.CUSTOMER if role and conversation.customer_id == user.pk else None
    if guest_token and conversation.guest_token_hash and secrets.compare_digest(
            hash_token(guest_token), conversation.guest_token_hash):
        return Sender.CUSTOMER
    return None


def find_conversation(pk, user, guest_token=""):
    """(conversation, side); raises Conversation.DoesNotExist without access."""
    conversation = Conversation.objects.select_related("customer", "assigned_agent").get(pk=pk)
    side = side_of(conversation, user, guest_token)
    if side is None:
        raise Conversation.DoesNotExist
    return conversation, side
