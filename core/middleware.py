"""Middlewares equivalentes a HiddenHttpMethodFilter, SesionActivaPublicoInterceptor y NoStoreCacheFilter."""
from django.shortcuts import redirect

from core.utils import url_panel

RUTAS_PUBLICAS = {"/", "/mision", "/vision", "/objetivos", "/servicios-publicos", "/servicios/publicos", "/login", "/register"}
NO_CACHE = "no-store, no-cache, must-revalidate, max-age=0"


class MethodOverrideMiddleware:
    """Permite PUT/PATCH/DELETE desde formularios HTML mediante el campo oculto `_method`."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == "POST":
            metodo = request.POST.get("_method", "").upper()  # parsea POST/FILES antes de cambiar el método
            if metodo in {"PUT", "PATCH", "DELETE"}:
                request.method = metodo
        return self.get_response(request)


class SesionActivaPublicoMiddleware:
    """Con sesión activa, las páginas públicas redirigen al panel (no se muestra 'volver a entrar')."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        usuario = getattr(request, "user", None)
        if request.method == "GET" and usuario is not None and usuario.is_authenticated:
            ruta = request.path if request.path == "/" else request.path.rstrip("/")
            if ruta in RUTAS_PUBLICAS:
                respuesta = redirect(url_panel(usuario.rol))
                respuesta["Cache-Control"] = NO_CACHE
                return respuesta
        return self.get_response(request)


class NoStoreCacheMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        respuesta = self.get_response(request)
        if not request.path.endswith(".ico"):
            respuesta["Cache-Control"] = NO_CACHE
            respuesta["Pragma"] = "no-cache"
            respuesta["Expires"] = "0"
        return respuesta
