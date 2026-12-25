"""Deleting a chat (or its customer) also removes the uploaded files, which the database cannot do."""
from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import Attachment


@receiver(post_delete, sender=Attachment)
def delete_file(instance, **kwargs):
    file = instance.file
    if file:
        # After the commit: a rolled back delete must not lose the file.
        transaction.on_commit(lambda: file.storage.delete(file.name), robust=True)
