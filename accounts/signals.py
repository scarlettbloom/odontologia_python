from allauth.account.models import EmailAddress
from allauth.account.signals import email_confirmed, user_signed_up
from django.contrib.auth.signals import user_logged_in
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Cliente, Rol, Usuario
from .passwords import crear_url_establecer_contrasena


@receiver(post_save, sender=Usuario)
def verificar_correo_equipo(sender, instance, **kwargs):
    if instance.rol not in (Rol.EMPLEADO, Rol.ADMINISTRADOR) or not instance.email:
        return

    email = instance.email.strip().lower()
    correo = EmailAddress.objects.filter(
        user=instance,
        email__iexact=email,
    ).first()
    if correo is None:
        EmailAddress.objects.filter(user=instance, primary=True).update(primary=False)
        EmailAddress.objects.create(
            user=instance,
            email=email,
            primary=True,
            verified=True,
        )
        return

    EmailAddress.objects.filter(user=instance, primary=True).exclude(
        pk=correo.pk,
    ).update(primary=False)
    if correo.email != email or not correo.primary or not correo.verified:
        correo.email = email
        correo.primary = True
        correo.verified = True
        correo.save(update_fields=["email", "primary", "verified"])


@receiver(user_signed_up)
def alta_google(sender, request, user, **kwargs):
    """Cuenta nueva por Google: crea ficha y da bienvenida solo si el correo está verificado."""
    Cliente.objects.get_or_create(usuario=user)
    enviar_bienvenida_verificada(user, request)


@receiver(email_confirmed)
def bienvenida_al_verificar_correo(sender, request, email_address, **kwargs):
    enviar_bienvenida_verificada(email_address.user, request)


def enviar_bienvenida_verificada(user, request):
    if (
        getattr(request, "_bienvenida_email_attempted", False)
        or user.bienvenida_enviada
        or not EmailAddress.objects.filter(
            user=user,
            email__iexact=user.email,
            verified=True,
        ).exists()
    ):
        return

    # En un alta OAuth, user_signed_up y user_logged_in pueden ocurrir en la
    # misma petición. Evita intentar dos veces; un login posterior sí reintenta.
    request._bienvenida_email_attempted = True

    from core.emails import enviar_bienvenida_usuario

    password_url = None
    if user.rol in (Rol.EMPLEADO, Rol.ADMINISTRADOR):
        password_url = crear_url_establecer_contrasena(request, user)

    if enviar_bienvenida_usuario(user.email, user.name, user.rol, password_url):
        user.bienvenida_enviada = True
        user.save(update_fields=["bienvenida_enviada"])


@receiver(user_logged_in)
def completar_ficha(sender, request, user, **kwargs):
    """Si un usuario CLIENTE existía sin ficha, se crea (igual que el servicio OAuth2 de Java)."""
    if user.rol == Rol.CLIENTE:
        Cliente.objects.get_or_create(usuario=user)
        # Reintenta el correo de bienvenida si falló durante el alta/verificación.
        enviar_bienvenida_verificada(user, request)
