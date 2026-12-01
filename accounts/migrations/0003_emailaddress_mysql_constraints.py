import re

from django.db import migrations


TABLE = "account_emailaddress"
PRIMARY_COLUMN = "primary_user_id"
VERIFIED_COLUMN = "verified_email"
PRIMARY_INDEX = "unique_primary_email_mysql"
VERIFIED_INDEX = "unique_verified_email_mysql"


def _duplicate_groups(cursor, table, column, condition):
    cursor.execute(
        f"SELECT COUNT(*) FROM ("
        f"SELECT {column} FROM {table} WHERE {condition} "
        f"GROUP BY {column} HAVING COUNT(*) > 1"
        f") AS duplicate_groups"
    )
    return cursor.fetchone()[0]


def add_mysql_constraints(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "mysql":
        return

    quote = schema_editor.quote_name
    table = quote(TABLE)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT CHARACTER_SET_NAME, COLLATION_NAME "
            "FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = 'email'",
            [TABLE],
        )
        email_collation = cursor.fetchone()
        if not email_collation or not all(email_collation):
            raise RuntimeError(f"No se pudo determinar la colación de {TABLE}.email.")
        charset, collation = email_collation
        if not re.fullmatch(r"[A-Za-z0-9_]+", charset) or not re.fullmatch(
            r"[A-Za-z0-9_]+", collation
        ):
            raise RuntimeError("El juego de caracteres o la colación de account_emailaddress no son válidos.")

        duplicates_primary = _duplicate_groups(cursor, table, "user_id", "`primary` = 1")
        duplicates_verified = _duplicate_groups(cursor, table, "email", "verified = 1")
        if duplicates_primary or duplicates_verified:
            raise RuntimeError(
                "No se pueden añadir las restricciones MySQL de EmailAddress: "
                f"hay {duplicates_primary} usuario(s) con varios correos principales y "
                f"{duplicates_verified} correo(s) verificado(s) duplicado(s). "
                "Corrige esos datos y vuelve a ejecutar migrate."
            )

        cursor.execute(
            f"ALTER TABLE {table} "
            f"ADD COLUMN {quote(PRIMARY_COLUMN)} BIGINT "
            "GENERATED ALWAYS AS (CASE WHEN `primary` = 1 THEN `user_id` ELSE NULL END) STORED, "
            f"ADD UNIQUE INDEX {quote(PRIMARY_INDEX)} ({quote(PRIMARY_COLUMN)}), "
            f"ADD COLUMN {quote(VERIFIED_COLUMN)} VARCHAR(254) "
            f"CHARACTER SET {charset} COLLATE {collation} "
            "GENERATED ALWAYS AS (CASE WHEN `verified` = 1 THEN `email` ELSE NULL END) STORED, "
            f"ADD UNIQUE INDEX {quote(VERIFIED_INDEX)} ({quote(VERIFIED_COLUMN)})"
        )


def remove_mysql_constraints(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "mysql":
        return

    quote = schema_editor.quote_name
    schema_editor.execute(
        f"ALTER TABLE {quote(TABLE)} "
        f"DROP INDEX {quote(PRIMARY_INDEX)}, "
        f"DROP INDEX {quote(VERIFIED_INDEX)}, "
        f"DROP COLUMN {quote(PRIMARY_COLUMN)}, "
        f"DROP COLUMN {quote(VERIFIED_COLUMN)}"
    )


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("account", "0009_emailaddress_unique_primary_email"),
        ("accounts", "0002_usuario_apellido_usuario_desactivada_por_usuario"),
    ]

    operations = [
        migrations.RunPython(add_mysql_constraints, remove_mysql_constraints),
    ]
