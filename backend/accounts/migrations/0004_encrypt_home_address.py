# Encrypts User.home_address at rest, the same way 0003 did for tax_id (req 17).
# Step 1 switches the field to EncryptedTextField (still a text column, no schema change).
# Step 2 encrypts the addresses that were already saved in plain text.

import accounts.fields
from django.db import migrations

from accounts.fields import decrypt


def encrypt_existing(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT id, home_address FROM accounts_user WHERE home_address <> ''")
        for user_id, stored in cursor.fetchall():
            # .update() encrypts on save; decrypt() first means already-encrypted rows are not encrypted twice.
            User.objects.filter(pk=user_id).update(home_address=decrypt(stored))


def decrypt_existing(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT id, home_address FROM accounts_user WHERE home_address <> ''")
        for user_id, stored in cursor.fetchall():
            cursor.execute("UPDATE accounts_user SET home_address = %s WHERE id = %s", [decrypt(stored), user_id])


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0003_encrypt_tax_id'),
    ]

    operations = [
        migrations.AlterField(
            model_name='user',
            name='home_address',
            field=accounts.fields.EncryptedTextField(blank=True),
        ),
        migrations.RunPython(encrypt_existing, decrypt_existing),
    ]
