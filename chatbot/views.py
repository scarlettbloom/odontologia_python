import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import services


def _json_body(request):
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}


@login_required
@require_POST
def abrir(request):
    """HU-041: abrir chat / bienvenida."""
    data = services.abrir_chat(request.user)
    return JsonResponse(data)


@login_required
@require_GET
def historial_view(request):
    """HU-045: recuperar historial al restaurar."""
    return JsonResponse({"mensajes": services.historial(request.user)})


@login_required
@require_POST
def mensaje(request):
    """Procesa un mensaje del usuario y responde como Claudio."""
    body = _json_body(request)
    texto = body.get("mensaje") or body.get("texto") or ""
    result = services.procesar_mensaje(request.user, texto)
    if "error" in result:
        return JsonResponse(result, status=400)
    return JsonResponse(result)


@login_required
@require_POST
def reiniciar(request):
    data = services.reiniciar_conversacion(request.user)
    return JsonResponse(data)


@login_required
@require_http_methods(["GET"])
def estado(request):
    return JsonResponse({
        "autenticado": True,
        "nombre": request.user.name,
        "rol": request.user.rol,
    })
