"""JWT para la API REST (/api/**). La web usa sesiones de Django; el JWT queda para clientes externos."""
import base64
import datetime as dt

import jwt
from django.conf import settings
from django.contrib.auth import get_user_model

from .services import correo_verificado_o_no_requerido


def _clave():
    try:
        return base64.b64decode(settings.JWT_SECRET, validate=True)
    except Exception:
        return settings.JWT_SECRET.encode()


def generar_token(usuario):
    ahora = dt.datetime.now(dt.timezone.utc)
    return jwt.encode(
        {
            "sub": usuario.email,
            "uid": usuario.pk,
            "rol": usuario.rol.upper(),
            "name": usuario.name,
            "iat": ahora,
            "exp": ahora + dt.timedelta(seconds=settings.JWT_EXPIRACION_SEGUNDOS),
        },
        _clave(),
        algorithm="HS256",
    )


def usuario_desde_token(token):
    try:
        datos = jwt.decode(token, _clave(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    usuario = get_user_model().objects.filter(email=datos.get("sub")).first()
    if not usuario or not usuario.is_active:
        return None
    return usuario if correo_verificado_o_no_requerido(usuario) else None


class JWTBearerMiddleware:
    """Autentica peticiones /api/** con `Authorization: Bearer <token>`."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        cabecera = request.headers.get("Authorization", "")
        if request.path.startswith("/api/") and cabecera.startswith("Bearer "):
            usuario = usuario_desde_token(cabecera[7:])
            if usuario:
                request.user = usuario
        return self.get_response(request)
