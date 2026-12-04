from django.db import migrations


ROLES_EQUIPO = ("empleado", "administrador")


def verificar_correos_equipo(apps, schema_editor):
    Usuario = apps.get_model("accounts", "Usuario")
    EmailAddress = apps.get_model("account", "EmailAddress")
    database = schema_editor.connection.alias

    usuarios = list(
        Usuario.objects.using(database)
        .filter(rol__in=ROLES_EQUIPO)
        .values_list("pk", "email")
    )
    correos_reclamados = {}
    conflictos = set()
    for user_id, email in usuarios:
        normalizado = (email or "").strip().lower()
        if not normalizado:
            continue
        otro_usuario = correos_reclamados.get(normalizado)
        if otro_usuario is not None and otro_usuario != user_id:
            conflictos.update((otro_usuario, user_id))
        correos_reclamados[normalizado] = user_id
        if EmailAddress.objects.using(database).filter(
            email__iexact=normalizado,
            verified=True,
        ).exclude(user_id=user_id).exists():
            conflictos.add(user_id)

    if conflictos:
        ids = ", ".join(str(user_id) for user_id in sorted(conflictos))
        raise RuntimeError(
            "No se pudieron verificar automáticamente los correos de las cuentas "
            f"internas por direcciones duplicadas. Revisa los usuarios con ID: {ids}."
        )

    for user_id, email in usuarios:
        normalizado = (email or "").strip().lower()
        if not normalizado:
            continue

        direcciones = EmailAddress.objects.using(database)
        correo = direcciones.filter(
            user_id=user_id,
            email__iexact=normalizado,
        ).first()
        if correo is None:
            direcciones.filter(user_id=user_id, primary=True).update(primary=False)
            direcciones.create(
                user_id=user_id,
                email=normalizado,
                primary=True,
                verified=True,
            )
            continue

        direcciones.filter(user_id=user_id, primary=True).exclude(
            pk=correo.pk,
        ).update(primary=False)
        correo.email = normalizado
        correo.primary = True
        correo.verified = True
        correo.save(
            using=database,
            update_fields=["email", "primary", "verified"],
        )


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0009_emailaddress_unique_primary_email"),
        ("accounts", "0004_usuario_bienvenida_enviada"),
    ]

    operations = [
        migrations.RunPython(verificar_correos_equipo, migrations.RunPython.noop),
    ]
