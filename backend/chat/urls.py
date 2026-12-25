from django.urls import path

from . import views

CHAT = "conversations/<uuid:pk>/"

urlpatterns = [
    path("conversations/", views.ConversationListView.as_view(), name="start-conversation"),
    path(CHAT, views.ConversationDetailView.as_view(), name="chat-detail"),
    path(CHAT + "claim/", views.ConversationClaimView.as_view(), name="chat-claim"),
    path(CHAT + "close/", views.ConversationCloseView.as_view(), name="chat-close"),
    path(CHAT + "context/", views.CustomerContextView.as_view(), name="chat-context"),
    path(CHAT + "attachments/", views.AttachmentUploadView.as_view(), name="chat-upload"),
    path(CHAT + "attachments/<int:attachment_id>/", views.AttachmentDownloadView.as_view(), name="chat-attachment"),
]
