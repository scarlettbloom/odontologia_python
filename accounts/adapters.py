import logging
import re

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter

from core.emails import enviar_restablecimiento_contrasena
from .models import EstadoUsuario, Rol
from .passwords import crear_url_establecer_contrasena

log = logging.getLogger(__name__)


class AccountAdapter(DefaultAccountAdapter):
    """Only accounts with a verified address may receive password-reset emails."""

    def send_password_reset_mail(self, user, email, context):
        if user.rol not in (Rol.EMPLEADO, Rol.ADMINISTRADOR, Rol.CLIENTE):
            return
        if not user.is_active or not EmailAddress.objects.filter(
            user=user, email__iexact=email, verified=True
        ).exists():
            return
        url = crear_url_establecer_contrasena(self.request, user)
        enviar_restablecimiento_contrasena(email, user.name, url)


class SocialAdapter(DefaultSocialAccountAdapter):
    """Alta automática de clientes al entrar con Google (GoogleOAuth2UserService)."""

    def on_authentication_error(self, request, provider, error=None, exception=None, extra_context=None):
        # El callback de allauth responde 401 con una página genérica. Registra
        # metadatos útiles sin incluir state, code, tokens ni el mensaje remoto.
        context = extra_context or {}
        detalle = "none"
        if exception:
            mensaje = str(exception)
            if mensaje.startswith("Error retrieving access token:"):
                detalle = "token_exchange_rejected"
                coincidencia = re.search(r"[\"']error[\"']\s*:\s*[\"']([^\"']+)", mensaje)
                if coincidencia and re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", coincidencia.group(1)):
                    detalle = f"token_exchange_{coincidencia.group(1)}"
            elif mensaje == "Request to user info failed":
                detalle = "userinfo_request_failed"
            else:
                detalle = "provider_error"
        log.warning(
            "Error OAuth social: provider=%s error=%s exception=%s detalle=%s state_id_present=%s",
            provider.id,
            getattr(error, "value", error),
            type(exception).__name__ if exception else "none",
            detalle,
            bool(context.get("state_id")),
        )

    def populate_user(self, request, sociallogin, data):
        usuario = sociallogin.user
        usuario.email = data.get("email") or ""
        nombre = data.get("name") or " ".join(filter(None, [data.get("first_name"), data.get("last_name")]))
        usuario.name = nombre or "Usuario Google"
        usuario.apellido = data.get("last_name") or ""
        usuario.rol = Rol.CLIENTE
        usuario.set_unusable_password()
        return usuario

    def pre_social_login(self, request, sociallogin):
        usuario = sociallogin.user
        if usuario.pk and usuario.desactivada_por_usuario:
            usuario.estado = EstadoUsuario.ACTIVO
            usuario.desactivada_por_usuario = False
            usuario.save(update_fields=["estado", "desactivada_por_usuario", "updated_at"])
