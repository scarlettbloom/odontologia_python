from allauth.socialaccount.adapter import DefaultSocialAccountAdapter

from .models import EstadoUsuario, Rol


class SocialAdapter(DefaultSocialAccountAdapter):
    """Alta automática de clientes al entrar con Google (GoogleOAuth2UserService)."""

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
