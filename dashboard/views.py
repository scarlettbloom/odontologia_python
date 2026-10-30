from datetime import date

from django.shortcuts import render

from accounts.models import Rol
from core.decorators import rol_requerido
from core.utils import parse_entero

from . import services

ANIO_MINIMO = 2026
MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]


@rol_requerido(Rol.ADMINISTRADOR, Rol.EMPLEADO)
def dashboard(request):
    anio = parse_entero(request.GET.get("anio")) or max(date.today().year, ANIO_MINIMO)
    mes = parse_entero(request.GET.get("mes"))
    error = None
    if anio < ANIO_MINIMO:
        error, anio = f"El año no puede ser anterior a {ANIO_MINIMO}.", ANIO_MINIMO
    return render(request, "dashboard/index.html", {
        "stats": services.obtener_estadisticas(anio, mes), "meses": list(enumerate(MESES, 1)), "error": error})
