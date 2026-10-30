from django.db.models import Q

from citas.models import Cita
from core.exceptions import BusinessError

from .models import Servicio


def buscar_con_filtros(search="", costo_min=None, costo_max=None):
    qs = Servicio.objects.order_by("nombre")
    search = (search or "").strip()
    if search:
        qs = qs.filter(Q(nombre__icontains=search) | Q(descripcion__icontains=search))
    if costo_min is not None:
        qs = qs.filter(costo__gte=costo_min)
    if costo_max is not None:
        qs = qs.filter(costo__lte=costo_max)
    return qs


def eliminar(id_servicio):
    servicio = Servicio.objects.get(pk=id_servicio)
    if Cita.objects.filter(servicio=servicio).exists():
        raise BusinessError("No se puede eliminar el servicio porque tiene citas relacionadas.")
    servicio.delete()
