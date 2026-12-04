from django.contrib.auth.tokens import default_token_generator
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode


def crear_url_establecer_contrasena(request, usuario):
    uidb64 = urlsafe_base64_encode(force_bytes(usuario.pk))
    token = default_token_generator.make_token(usuario)
    ruta = reverse(
        "establecer_contrasena_staff",
        kwargs={"uidb64": uidb64, "token": token},
    )
    return request.build_absolute_uri(ruta)
