from allauth.account.signals import user_signed_up
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

from .models import Cliente, Rol


@receiver(user_signed_up)
def alta_google(sender, request, user, **kwargs):
    """Cuenta nueva por Google: ficha de Cliente + correo de bienvenida."""
    Cliente.objects.get_or_create(usuario=user)
    from core.emails import enviar_bienvenida

    enviar_bienvenida(user.email, user.name)


@receiver(user_logged_in)
def completar_ficha(sender, request, user, **kwargs):
    """Si un usuario CLIENTE existía sin ficha, se crea (igual que el servicio OAuth2 de Java)."""
    if user.rol == Rol.CLIENTE:
        Cliente.objects.get_or_create(usuario=user)
