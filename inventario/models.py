from urllib.parse import quote

from django.db import models
from django.utils import timezone


class EstadoInventario(models.TextChoices):
    ACTIVO = "ACTIVO", "Activo"
    INACTIVO = "INACTIVO", "Inactivo"


class TipoMovimiento(models.TextChoices):
    ENTRADA = "ENTRADA", "Entrada"
    SALIDA = "SALIDA", "Salida"


class Proveedor(models.Model):
    nombre = models.CharField(max_length=255, unique=True)
    contacto = models.CharField(max_length=255, null=True, blank=True)
    telefono = models.CharField(max_length=255, null=True, blank=True)
    email = models.CharField(max_length=255, null=True, blank=True)
    direccion = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    updated_at = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        db_table = "proveedores"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Producto(models.Model):
    """Catálogo base de productos (tabla `producto`)."""

    id_producto = models.AutoField(primary_key=True, db_column="idproducto")
    nombre = models.CharField(max_length=50, null=True)
    marca = models.CharField(max_length=50, null=True, blank=True)
    precio = models.DecimalField(max_digits=10, decimal_places=2, null=True)
    descripcion = models.TextField(null=True, blank=True)
    proveedor = models.ForeignKey(Proveedor, on_delete=models.CASCADE, null=True, blank=True, db_column="proveedor_id",
                                  related_name="productos")

    class Meta:
        db_table = "producto"


class Inventario(models.Model):
    """Existencias (tabla `inventario`). `version` implementa el bloqueo optimista de @Version."""

    id_inventario = models.AutoField(primary_key=True, db_column="idinventario")
    version = models.BigIntegerField(default=0)
    nombre = models.CharField(max_length=50, null=True)
    stock = models.IntegerField()
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2, null=True)
    nombre_proveedor = models.CharField(max_length=50, null=True, blank=True)
    producto = models.ForeignKey(Producto, on_delete=models.SET_NULL, null=True, blank=True, db_column="idproducto")
    descripcion = models.TextField(null=True, blank=True)
    imagen = models.CharField(max_length=255, null=True, blank=True)
    ultima_actualizacion = models.DateTimeField(null=True, blank=True)
    estado = models.CharField(max_length=20, choices=EstadoInventario.choices, default=EstadoInventario.ACTIVO)

    class Meta:
        db_table = "inventario"

    @property
    def imagen_url(self):
        """Normaliza la ruta guardada (http, /uploads/..., static/img/..., img/...) y añade ?v= anti-caché."""
        valor = (self.imagen or "").strip().replace("\\", "/")
        if not valor:
            return "/static/img/producto-default.svg"
        if valor.startswith(("http://", "https://")):
            return self._cache(valor)
        if valor.startswith("/uploads/"):
            return self._cache(valor)
        for marca in ("static/img/", "img/"):
            if marca in valor:
                return self._cache("/static/img/" + self._codificar(valor.split(marca, 1)[1]))
        if valor.startswith("/"):
            return self._cache(valor)
        if valor.startswith("uploads/"):
            return self._cache("/" + self._codificar(valor))
        return self._cache("/static/img/" + self._codificar(valor))

    def _cache(self, url):
        version = int((self.ultima_actualizacion or timezone.now()).timestamp())
        return f"{url}{'&' if '?' in url else '?'}v={version}"

    @staticmethod
    def _codificar(ruta):
        return "/".join(quote(s, safe="") for s in ruta.split("/") if s.strip())


class MovimientoStock(models.Model):
    """Entradas y salidas de inventario (tabla `movimiento_stocks`)."""

    fecha = models.DateField(default=timezone.localdate)
    producto = models.CharField(max_length=255)
    tipo = models.CharField(max_length=20, choices=TipoMovimiento.choices)
    cantidad = models.IntegerField()
    responsable = models.CharField(max_length=255)
    producto_id = models.BigIntegerField(null=True, blank=True)
    descripcion = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    updated_at = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        db_table = "movimiento_stocks"
        ordering = ["-fecha"]
