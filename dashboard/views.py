from datetime import date

from django.shortcuts import render

from accounts.models import Rol
from core.decorators import rol_requerido
from core.utils import parse_entero
from core import reportes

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


@rol_requerido(Rol.ADMINISTRADOR, Rol.EMPLEADO)
def dashboard_reporte(request, panel, formato):
    anio = parse_entero(request.GET.get("anio")) or max(date.today().year, ANIO_MINIMO)
    mes = parse_entero(request.GET.get("mes"))
    if anio < ANIO_MINIMO:
        anio = ANIO_MINIMO
    stats = services.obtener_estadisticas(anio, mes)
    periodo = MESES[stats.mes - 1] if stats.mes else "Todo el año"
    criterios = reportes.filtros(Año=stats.anio, Mes=periodo)
    encabezados = ["Métrica", "Valor"]
    filas = [
        ["Total de citas", stats.total_citas],
        ["Pendientes", stats.pendientes],
        ["Atendidas", stats.atendidas],
        ["Canceladas", stats.canceladas],
        ["Ingresos (citas atendidas)", reportes.moneda(stats.ingresos)],
    ]
    detalle_citas = []
    for cita in services.citas_atendidas(stats.anio, stats.mes):
        usuario = cita.cliente.usuario if cita.cliente and cita.cliente.usuario else None
        paciente = " ".join(filter(None, [usuario.name, usuario.apellido])) if usuario else "-"
        detalle_citas.append([
            cita.pk,
            cita.fecha_entrada,
            paciente,
            cita.servicio.nombre if cita.servicio else "-",
            cita.servicio.costo if cita.servicio else 0,
        ])
    nombre = f"estadisticas_{stats.anio}" + (f"_{stats.mes:02d}" if stats.mes else "")
    return reportes.respuesta_estadisticas(
        formato, "Reporte de estadísticas", encabezados, filas, criterios, nombre, detalle_citas
    )
