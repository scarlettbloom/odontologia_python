from allauth.socialaccount.adapter import DefaultSocialAccountAdapter

from .models import Rol


class SocialAdapter(DefaultSocialAccountAdapter):
    """Alta automática de clientes al entrar con Google (GoogleOAuth2UserService)."""

    def populate_user(self, request, sociallogin, data):
        usuario = sociallogin.user
        usuario.email = data.get("email") or ""
        nombre = data.get("name") or " ".join(filter(None, [data.get("first_name"), data.get("last_name")]))
        usuario.name = nombre or "Usuario Google"
        usuario.rol = Rol.CLIENTE
        usuario.set_unusable_password()
        return usuario
