from django.urls import path

from . import views

CHAT = "conversations/<uuid:pk>/"

urlpatterns = [
    path("conversations/", views.ConversationListView.as_view(), name="start-conversation"),
    path(CHAT, views.ConversationDetailView.as_view(), name="chat-detail"),
    path(CHAT + "claim/", views.ConversationClaimView.as_view(), name="chat-claim"),
]
