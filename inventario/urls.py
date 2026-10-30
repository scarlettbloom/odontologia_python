from django.urls import path

from . import views as v

urlpatterns = [
    path("inventario", v.inventario_index, name="inventario"),
    path("inventario/reporte/<str:formato>", v.inventario_reporte),
    path("inventario/<int:id_inv>", v.inventario_detalle),
    path("inventario/<int:id_inv>/estado", v.inventario_estado),
    path("admin/proveedores", v.proveedores_index, name="proveedores"),
    path("admin/proveedores/reporte/<str:formato>", v.proveedores_reporte),
    path("admin/proveedores/<int:id_prov>", v.proveedor_detalle),
]
