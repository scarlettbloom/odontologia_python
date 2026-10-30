import bcrypt
from django.contrib.auth.backends import ModelBackend

from .models import Usuario

PREFIJOS_BCRYPT = ("$2a$", "$2b$", "$2y$")


def password_valida(usuario, password):
    """Verifica contraseña (BCrypt de Spring o hash nativo de Django) sin importar si la cuenta está activa."""
    guardado = usuario.password or ""
    if guardado.startswith(PREFIJOS_BCRYPT):
        try:
            return bcrypt.checkpw(password.encode(), guardado.encode())
        except ValueError:
            return False
    return usuario.check_password(password)


class UsuarioBackend(ModelBackend):
    """Autenticación por correo. Acepta contraseñas BCrypt generadas por Spring/Laravel ($2a$/$2y$)
    y las re-hashea al formato nativo de Django en el primer login correcto."""

    def authenticate(self, request, email=None, password=None, username=None, **kwargs):
        email = email or username
        if not email or password is None:
            return None
        try:
            usuario = Usuario.objects.get(email__iexact=email.strip())
        except Usuario.DoesNotExist:
            return None
        ok = password_valida(usuario, password)
        if ok and (usuario.password or "").startswith(PREFIJOS_BCRYPT):
            usuario.set_password(password)  # re-hash al formato nativo de Django
            usuario.save(update_fields=["password"])
        return usuario if ok and self.user_can_authenticate(usuario) else None
