import re

from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import Rol
from core import reportes
from core.decorators import rol_requerido
from core.exceptions import BusinessError
from core.utils import flash_error, flash_ok, fmt_dt, parse_decimal, parse_entero, parse_fecha

from . import services
from .models import EstadoInventario, Inventario, Proveedor

STAFF = (Rol.ADMINISTRADOR, Rol.EMPLEADO)
PATRON_NOMBRE = r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ ]+"
PATRON_PRECIO = r"[0-9]+(?:\.[0-9]{1,2})?"
PATRON_TELEFONO = r"[0-9]{1,10}"


def _filtros(g):
    return dict(buscar=g.get("buscar", ""), proveedor=g.get("proveedor") or None, estado=g.get("estado") or None,
                stock_min=parse_entero(g.get("stockMinimo")), stock_max=parse_entero(g.get("stockMaximo")))


def _campos(p):
    nombre = p.get("nombre", "").strip()
    proveedor = (p.get("nombreProveedor") or "").strip()
    stock_texto = p.get("stock", "").strip()
    precio_texto = p.get("precioUnitario", "").strip()

    if not re.fullmatch(PATRON_NOMBRE, nombre):
        raise BusinessError("El nombre del producto solo puede contener letras y espacios.")
    if proveedor and not re.fullmatch(PATRON_NOMBRE, proveedor):
        raise BusinessError("El nombre del proveedor solo puede contener letras y espacios.")
    if not re.fullmatch(r"[0-9]+", stock_texto):
        raise BusinessError("El stock debe contener solo números enteros.")
    if not re.fullmatch(PATRON_PRECIO, precio_texto):
        raise BusinessError("El precio unitario debe ser numérico y no puede contener letras.")

    return dict(nombre=nombre, stock=parse_entero(stock_texto),
                precio=parse_decimal(precio_texto), nombre_proveedor=proveedor or None,
                descripcion=p.get("descripcion"))


@rol_requerido(*STAFF)
def inventario_index(request):
    if request.method == "POST":
        try:
            imagen = services.guardar_imagen(request.FILES.get("imagen"))
            services.crear(imagen=imagen, **_campos(request.POST))
            flash_ok(request, "Producto agregado al inventario.")
        except BusinessError as e:
            flash_error(request, str(e))
        return redirect("/inventario")
    try:
        items = services.buscar_con_filtros(**_filtros(request.GET))
    except BusinessError as e:
        flash_error(request, str(e))
        return redirect("/inventario")
    return render(request, "inventario/index.html", {
        "items": items, "proveedores": Proveedor.objects.all(), "estados": EstadoInventario.choices,
        "alertas_stock": services.buscar_stock_bajo(), "umbral_stock_bajo": services.UMBRAL_STOCK_BAJO,
        "f": request.GET})


@rol_requerido(*STAFF)
def inventario_detalle(request, id_inv):
    get_object_or_404(Inventario, pk=id_inv)
    try:
        if request.method == "PUT":
            eliminar = request.POST.get("eliminarImagen") in ("true", "on", "1")
            nueva = None if eliminar else services.guardar_imagen(request.FILES.get("imagen"))
            services.actualizar(id_inv, imagen_nueva=nueva, eliminar_imagen=eliminar, **_campos(request.POST))
            flash_ok(request, "Producto actualizado correctamente.")
        elif request.method == "DELETE":
            Inventario.objects.filter(pk=id_inv).delete()
            flash_ok(request, "Producto eliminado correctamente.")
    except BusinessError as e:
        flash_error(request, str(e))
    return redirect("/inventario")


@rol_requerido(*STAFF)
def inventario_estado(request, id_inv):
    get_object_or_404(Inventario, pk=id_inv)
    services.toggle_estado(id_inv)
    flash_ok(request, "Estado del producto actualizado.")
    return redirect("/inventario")


@rol_requerido(*STAFF)
def inventario_reporte(request, formato):
    try:
        items = services.buscar_con_filtros(**_filtros(request.GET))
    except BusinessError as e:
        flash_error(request, str(e))
        return redirect("/inventario")
    g = request.GET
    filas = [[i.pk, i.nombre, i.stock, i.precio_unitario, i.nombre_proveedor or "-", i.estado] for i in items]
    crit = reportes.filtros(Búsqueda=g.get("buscar"), Proveedor=g.get("proveedor"), Estado=g.get("estado"),
                            **{"Stock mínimo": g.get("stockMinimo"), "Stock máximo": g.get("stockMaximo")})
    return reportes.respuesta_reporte(formato, "Reporte de inventario",
                                      ["ID", "Producto", "Stock", "Precio", "Proveedor", "Estado"], filas, crit, "inventario")


# ── Proveedores (/admin/proveedores) ────────────────────────────────
def _datos_prov(p):
    nombre = p.get("nombre", "").strip()
    if not nombre:
        raise BusinessError("El nombre del proveedor es obligatorio.")
    if not re.fullmatch(PATRON_NOMBRE, nombre):
        raise BusinessError("El nombre del proveedor solo puede contener letras y espacios.")
    telefono = (p.get("telefono") or "").strip()
    if telefono and not re.fullmatch(PATRON_TELEFONO, telefono):
        raise BusinessError("El teléfono solo puede contener números y máximo 10 dígitos.")
    contacto = (p.get("contacto") or "").strip()
    if contacto and not re.fullmatch(PATRON_NOMBRE, contacto):
        raise BusinessError("El contacto solo puede contener letras y espacios.")
    return {"nombre": nombre, "contacto": contacto or None, "telefono": telefono or None,
            "email": p.get("email") or None, "direccion": p.get("direccion") or None}


@rol_requerido(Rol.ADMINISTRADOR)
def proveedores_index(request):
    if request.method == "POST":
        try:
            services.crear_proveedor(_datos_prov(request.POST))
            flash_ok(request, "Proveedor creado correctamente.")
        except BusinessError as e:
            flash_error(request, str(e))
        return redirect("/admin/proveedores")
    g = request.GET
    provs = services.buscar_proveedores(g.get("search", ""), parse_fecha(g.get("fechaDesde")), parse_fecha(g.get("fechaHasta")))
    return render(request, "proveedores/index.html", {"proveedores": provs, "f": g})


@rol_requerido(Rol.ADMINISTRADOR)
def proveedor_detalle(request, id_prov):
    get_object_or_404(Proveedor, pk=id_prov)
    try:
        if request.method == "PUT":
            services.actualizar_proveedor(id_prov, _datos_prov(request.POST))
            flash_ok(request, "Proveedor actualizado correctamente.")
        elif request.method == "DELETE":
            Proveedor.objects.filter(pk=id_prov).delete()
            flash_ok(request, "Proveedor eliminado correctamente.")
    except BusinessError as e:
        flash_error(request, str(e))
    return redirect("/admin/proveedores")


@rol_requerido(Rol.ADMINISTRADOR)
def proveedores_reporte(request, formato):
    g = request.GET
    provs = services.buscar_proveedores(g.get("search", ""), parse_fecha(g.get("fechaDesde")), parse_fecha(g.get("fechaHasta")))
    filas = [[p.pk, p.nombre, p.contacto or "-", p.telefono or "-", p.email or "-", p.direccion or "-", fmt_dt(p.created_at)] for p in provs]
    crit = reportes.filtros(Búsqueda=g.get("search"), Desde=g.get("fechaDesde"), Hasta=g.get("fechaHasta"))
    return reportes.respuesta_reporte(formato, "Reporte de proveedores",
                                      ["ID", "Nombre", "Contacto", "Teléfono", "Correo", "Dirección", "Registro"], filas, crit, "proveedores")
