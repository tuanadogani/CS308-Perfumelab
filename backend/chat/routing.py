from django.urls import path

from .consumers import ConversationConsumer, QueueConsumer

websocket_urlpatterns = [
    path("ws/chat/conversations/<uuid:pk>/", ConversationConsumer.as_asgi()),
    path("ws/chat/queue/", QueueConsumer.as_asgi()),
]
