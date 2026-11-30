"""InventarioService, ProveedorService, ProductoImagenService y MovimientoStockService de Spring."""
import uuid
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.exceptions import BusinessError

from .models import EstadoInventario, Inventario, MovimientoStock, Proveedor

EXTENSIONES = {"jpg", "jpeg", "png", "webp"}
TIPOS = {"image/jpeg", "image/png", "image/webp"}
UMBRAL_STOCK_BAJO = 5


# ── Inventario ──────────────────────────────────────────────────────
def buscar_stock_bajo():
    return Inventario.objects.filter(
        estado=EstadoInventario.ACTIVO, stock__lte=UMBRAL_STOCK_BAJO
    ).order_by("stock", "nombre")


def buscar_con_filtros(buscar="", proveedor=None, estado=None, stock_min=None, stock_max=None):
    if stock_min is not None and stock_max is not None and stock_min > stock_max:
        raise BusinessError("El stock mínimo no puede ser mayor que el máximo.")
    qs = Inventario.objects.order_by("nombre")
    buscar = (buscar or "").strip()
    if buscar:
        qs = qs.filter(Q(nombre__icontains=buscar) | Q(nombre_proveedor__icontains=buscar) | Q(descripcion__icontains=buscar))
    if proveedor:
        qs = qs.filter(nombre_proveedor=proveedor)
    if estado:
        qs = qs.filter(estado=estado)
    if stock_min is not None:
        qs = qs.filter(stock__gte=stock_min)
    if stock_max is not None:
        qs = qs.filter(stock__lte=stock_max)
    return qs


def validar_datos(nombre, stock, precio):
    if not nombre or not nombre.strip():
        raise BusinessError("El nombre del producto es obligatorio.")
    if stock is None or stock < 0:
        raise BusinessError("El stock no puede ser negativo.")
    if precio is None or precio <= 0:
        raise BusinessError("El precio unitario debe ser mayor que cero.")


def crear(nombre, stock, precio, nombre_proveedor, descripcion, imagen):
    validar_datos(nombre, stock, precio)
    return Inventario.objects.create(
        nombre=nombre, stock=stock, precio_unitario=precio, nombre_proveedor=nombre_proveedor or None,
        descripcion=descripcion or None, imagen=imagen, estado=EstadoInventario.ACTIVO,
        ultima_actualizacion=timezone.now())


def actualizar(id_inv, nombre, stock, precio, nombre_proveedor, descripcion, imagen_nueva, eliminar_imagen):
    """Edición manual (única vía que modifica stock a mano). No toca estado ni producto."""
    validar_datos(nombre, stock, precio)
    item = Inventario.objects.get(pk=id_inv)
    item.nombre, item.stock, item.precio_unitario = nombre, stock, precio
    item.nombre_proveedor, item.descripcion = nombre_proveedor or None, descripcion or None
    if eliminar_imagen:
        item.imagen = None
    elif imagen_nueva:
        item.imagen = imagen_nueva
    item.ultima_actualizacion = timezone.now()
    item.version += 1
    item.save()
    return item


def toggle_estado(id_inv):
    item = Inventario.objects.get(pk=id_inv)
    item.estado = EstadoInventario.INACTIVO if item.estado == EstadoInventario.ACTIVO else EstadoInventario.ACTIVO
    item.ultima_actualizacion = timezone.now()
    item.version += 1
    item.save()
    return item


@transaction.atomic
def descontar_stock(id_inv, cantidad):
    """Descuenta con bloqueo de fila (el repositorio Java usaba PESSIMISTIC_WRITE en findById)."""
    if cantidad <= 0:
        raise BusinessError("La cantidad a descontar debe ser mayor que cero.")
    item = Inventario.objects.select_for_update().get(pk=id_inv)
    if item.stock < cantidad:
        raise BusinessError(f"No hay suficiente stock de {item.nombre}. Stock disponible: {item.stock}")
    item.stock -= cantidad
    item.ultima_actualizacion = timezone.now()
    item.version += 1
    item.save()
    return item


@transaction.atomic
def aumentar_stock(id_inv, cantidad):
    if cantidad <= 0:
        raise BusinessError("La cantidad a aumentar debe ser mayor que cero.")
    item = Inventario.objects.select_for_update().get(pk=id_inv)
    item.stock += cantidad
    item.ultima_actualizacion = timezone.now()
    item.version += 1
    item.save()
    return item


def validar_disponible_para_venta(item):
    if item.estado != EstadoInventario.ACTIVO:
        raise BusinessError("El producto no está disponible para la venta.")
    if not item.stock or item.stock <= 0:
        raise BusinessError(f"El producto {item.nombre} no tiene stock disponible.")


def registrar_movimiento(producto_id, nombre, tipo, cantidad, descripcion, responsable):
    return MovimientoStock.objects.create(
        producto_id=producto_id, producto=nombre, tipo=tipo, cantidad=cantidad,
        descripcion=descripcion, responsable=responsable)


# ── Imágenes de producto ────────────────────────────────────────────
def guardar_imagen(archivo):
    """Valida extensión y tipo; guarda con nombre UUID. Devuelve la ruta '/uploads/productos/<uuid>.<ext>'."""
    if not archivo:
        return None
    nombre = Path(archivo.name or "").name
    if not nombre or "." not in nombre or nombre.endswith("."):
        raise BusinessError("La imagen debe tener extensión JPG, JPEG, PNG o WEBP.")
    ext = nombre.rsplit(".", 1)[1].lower()
    if ext not in EXTENSIONES:
        raise BusinessError("La imagen debe ser JPG, JPEG, PNG o WEBP.")
    if archivo.content_type and archivo.content_type.lower() not in TIPOS:
        raise BusinessError("El tipo de archivo de la imagen no es válido.")
    destino_dir = Path(settings.MEDIA_ROOT) / "productos"
    destino_dir.mkdir(parents=True, exist_ok=True)
    archivo_nombre = f"{uuid.uuid4()}.{ext}"
    with open(destino_dir / archivo_nombre, "wb") as f:
        for trozo in archivo.chunks():
            f.write(trozo)
    return f"/uploads/productos/{archivo_nombre}"


# ── Proveedores ─────────────────────────────────────────────────────
def buscar_proveedores(search="", desde=None, hasta=None):
    qs = Proveedor.objects.order_by("nombre")
    search = (search or "").strip()
    if search:
        qs = qs.filter(Q(nombre__icontains=search) | Q(contacto__icontains=search) | Q(telefono__icontains=search)
                       | Q(email__icontains=search) | Q(direccion__icontains=search))
    if desde:
        qs = qs.filter(created_at__date__gte=desde)
    if hasta:
        qs = qs.filter(created_at__date__lte=hasta)
    return qs


def crear_proveedor(datos):
    if Proveedor.objects.filter(nombre__iexact=datos["nombre"]).exists():
        raise BusinessError("Ya existe un proveedor con ese nombre.")
    return Proveedor.objects.create(**datos)


def actualizar_proveedor(id_prov, datos):
    prov = Proveedor.objects.get(pk=id_prov)
    if Proveedor.objects.filter(nombre__iexact=datos["nombre"]).exclude(pk=id_prov).exists():
        raise BusinessError("Ya existe otro proveedor con ese nombre.")
    for campo, valor in datos.items():
        setattr(prov, campo, valor)
    prov.save()
    return prov
