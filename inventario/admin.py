from django.contrib import admin

from .models import Inventario, MovimientoStock, Producto, Proveedor

for m in (Inventario, MovimientoStock, Producto, Proveedor):
    admin.site.register(m)
