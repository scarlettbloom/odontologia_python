"""DashboardService.java: estadísticas por año y (opcionalmente) mes."""
import calendar
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.db.models import Count, Sum
from django.db.models.functions import Coalesce

from citas.models import Cita, EstadoCita


@dataclass
class Estadisticas:
    total_citas: int
    pendientes: int
    atendidas: int
    canceladas: int
    ingresos: Decimal
    anio: int
    mes: int | None


def _citas_periodo(anio, mes=None):
    mes = mes if mes and 1 <= mes <= 12 else None
    if mes:
        desde = datetime(anio, mes, 1)
        hasta = datetime(anio, mes, calendar.monthrange(anio, mes)[1], 23, 59, 59)
    else:
        desde, hasta = datetime(anio, 1, 1), datetime(anio, 12, 31, 23, 59, 59)
    return Cita.objects.filter(fecha_entrada__range=(desde, hasta)), mes


def citas_atendidas(anio, mes=None):
    qs, _ = _citas_periodo(anio, mes)
    return qs.filter(estado=EstadoCita.ATENDIDA).select_related(
        "cliente__usuario", "servicio"
    ).order_by("fecha_entrada", "pk")


def obtener_estadisticas(anio, mes=None):
    qs, mes = _citas_periodo(anio, mes)
    conteos = {e["estado"]: e["n"] for e in qs.values("estado").annotate(n=Count("pk"))}
    ingresos = qs.filter(estado=EstadoCita.ATENDIDA).aggregate(t=Coalesce(Sum("servicio__costo"), Decimal(0)))["t"]
    return Estadisticas(
        total_citas=qs.count(), pendientes=conteos.get(EstadoCita.PENDIENTE, 0),
        atendidas=conteos.get(EstadoCita.ATENDIDA, 0), canceladas=conteos.get(EstadoCita.CANCELADA, 0),
        ingresos=ingresos, anio=anio, mes=mes)
