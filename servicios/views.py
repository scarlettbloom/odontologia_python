import re

from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import Rol
from core import reportes
from core.decorators import rol_requerido
from core.exceptions import BusinessError
from core.utils import flash_error, flash_ok, parse_decimal

from . import services
from .models import Servicio

STAFF = (Rol.ADMINISTRADOR, Rol.EMPLEADO)


def _filtros(g):
    return dict(search=g.get("search", ""), costo_min=parse_decimal(g.get("costoMinimo")),
                costo_max=parse_decimal(g.get("costoMaximo")))


def _datos(p):
    nombre = p.get("nombre", "").strip()
    costo_texto = p.get("costo", "").strip()
    costo = parse_decimal(costo_texto)
    if not nombre:
        raise BusinessError("El nombre del servicio es obligatorio.")
    if not re.fullmatch(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ ]+", nombre):
        raise BusinessError("El nombre del servicio solo puede contener letras y espacios.")
    if (
        not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", costo_texto)
        or costo is None
        or not costo.is_finite()
    ):
        raise BusinessError("El costo debe ser un número válido.")
    if costo <= 0:
        raise BusinessError("El precio del servicio debe ser mayor que cero.")
    return {"nombre": nombre, "descripcion": p.get("descripcion") or None, "costo": costo}


@rol_requerido(*STAFF)
def servicios_index(request):
    if request.method == "POST":
        try:
            Servicio.objects.create(**_datos(request.POST))
            flash_ok(request, "Servicio creado correctamente.")
        except BusinessError as e:
            flash_error(request, str(e))
        return redirect("/servicios")
    return render(request, "servicios/index.html", {"servicios": services.buscar_con_filtros(**_filtros(request.GET)), "f": request.GET})


@rol_requerido(*STAFF)
def servicio_detalle(request, id_servicio):
    servicio = get_object_or_404(Servicio, pk=id_servicio)
    try:
        if request.method == "PUT":
            for k, v in _datos(request.POST).items():
                setattr(servicio, k, v)
            servicio.save()
            flash_ok(request, "Servicio actualizado correctamente.")
        elif request.method == "DELETE":
            services.eliminar(id_servicio)
            flash_ok(request, "Servicio eliminado correctamente.")
    except BusinessError as e:
        flash_error(request, str(e))
    return redirect("/servicios")


@rol_requerido(*STAFF)
def servicios_reporte(request, formato):
    qs = services.buscar_con_filtros(**_filtros(request.GET))
    g = request.GET
    return reportes.respuesta_reporte(
        formato, "Reporte de servicios", ["ID", "Servicio", "Descripción", "Costo"],
        [[s.pk, s.nombre, s.descripcion or "-", reportes.moneda(s.costo)] for s in qs],
        reportes.filtros(Búsqueda=g.get("search"), **{"Costo mínimo": g.get("costoMinimo"), "Costo máximo": g.get("costoMaximo")}),
        "servicios")


@rol_requerido(Rol.CLIENTE)
def servicios_publicos(request):
    return render(request, "servicios/publicos.html", {"servicios": Servicio.objects.order_by("nombre")})


@rol_requerido(Rol.CLIENTE)
def servicio_publico_detalle(request, id_servicio):
    servicio = get_object_or_404(Servicio, pk=id_servicio)
    return render(request, "servicios/detalle_publico.html", {"servicio": servicio})
