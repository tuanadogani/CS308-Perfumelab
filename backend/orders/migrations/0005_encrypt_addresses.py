# Encrypts the address copies kept on orders and deliveries (req 17).
# accounts/0004 encrypted User.home_address, but every order copied it in plain text into
# Order.shipping_address and Delivery.delivery_address, so the address could still be read there.
# Step 1 switches both fields to EncryptedTextField (still a text column, no schema change).
# Step 2 encrypts the addresses that were already saved in plain text.

import accounts.fields
from django.db import migrations

from accounts.fields import decrypt

# (model, table, column) of every plain-text address copy
COLUMNS = [("Order", "orders_order", "shipping_address"), ("Delivery", "orders_delivery", "delivery_address")]


def encrypt_existing(apps, schema_editor):
    for model_name, table, column in COLUMNS:
        model = apps.get_model("orders", model_name)
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(f"SELECT id, {column} FROM {table} WHERE {column} <> ''")
            rows = cursor.fetchall()
        for pk, stored in rows:
            # .update() encrypts on save; decrypt() first means already-encrypted rows are not encrypted twice.
            model.objects.filter(pk=pk).update(**{column: decrypt(stored)})


def decrypt_existing(apps, schema_editor):
    for _, table, column in COLUMNS:
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(f"SELECT id, {column} FROM {table} WHERE {column} <> ''")
            for pk, stored in cursor.fetchall():
                cursor.execute(f"UPDATE {table} SET {column} = %s WHERE id = %s", [decrypt(stored), pk])


class Migration(migrations.Migration):

    dependencies = [
        ('orders', '0004_backfill_deliveries'),
    ]

    operations = [
        migrations.AlterField(
            model_name='delivery',
            name='delivery_address',
            field=accounts.fields.EncryptedTextField(),
        ),
        migrations.AlterField(
            model_name='order',
            name='shipping_address',
            field=accounts.fields.EncryptedTextField(),
        ),
        migrations.RunPython(encrypt_existing, decrypt_existing),
    ]
