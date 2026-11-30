"""Middlewares equivalentes a HiddenHttpMethodFilter, SesionActivaPublicoInterceptor y NoStoreCacheFilter."""
from django.shortcuts import redirect

from core.utils import url_panel

RUTAS_PUBLICAS = {"/", "/mision", "/vision", "/objetivos", "/servicios-publicos", "/servicios/publicos", "/login", "/register"}
NO_CACHE = "no-store, no-cache, must-revalidate, max-age=0"


class MethodOverrideMiddleware:
    """Permite PUT/PATCH/DELETE desde formularios HTML mediante el campo oculto _method.

    Tiene que ir después de CsrfViewMiddleware. Ese middleware solo lee
    csrfmiddlewaretoken del cuerpo si el método sigue siendo POST; los
    formularios de editar y borrar no envían la cabecera X-CSRFToken.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method == "POST":
            metodo = request.POST.get("_method", "").upper()

            if metodo in {"PUT", "PATCH", "DELETE"}:
                request.method = metodo

        return None


class SesionActivaPublicoMiddleware:
    """Con sesión activa, las páginas públicas redirigen al panel (no se muestra 'volver a entrar')."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        usuario = getattr(request, "user", None)
        if request.method == "GET" and usuario is not None and usuario.is_authenticated:
            ruta = request.path if request.path == "/" else request.path.rstrip("/")
            es_catalogo_servicios_cliente = ruta == "/servicios/publicos" and usuario.rol == "cliente"
            if ruta in RUTAS_PUBLICAS and not es_catalogo_servicios_cliente:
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
