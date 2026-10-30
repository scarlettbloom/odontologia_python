"""Carga de datos de demostración (CargaMasivaService.java). Solo actúa si la base está vacía.

Uso:  python manage.py carga_masiva [--clientes 40]
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Cliente, Rol, Usuario
from citas.models import Cita, EstadoCita
from inventario.models import EstadoInventario, Inventario, Producto, Proveedor
from servicios.models import Servicio

SERVICIOS = [
    ("Consulta general", "Valoracion odontologica inicial", "80000"),
    ("Limpieza dental", "Profilaxis y detartraje", "120000"),
    ("Blanqueamiento", "Blanqueamiento en consultorio", "250000"),
    ("Ortodoncia control", "Control de brackets", "90000"),
    ("Extraccion simple", "Extraccion de pieza dental", "150000"),
    ("Resina", "Obturacion en resina", "110000"),
    ("Endodoncia", "Tratamiento de conductos", "380000"),
    ("Implante", "Implante dental unitario", "1800000"),
]
PRODUCTOS = [("Guantes nitrilo", "MediGlove", "35000", 0), ("Mascarillas", "SafeMask", "28000", 0),
             ("Anestesia local", "AnesFarma", "45000", 1), ("Resina composite", "3M", "95000", 1),
             ("Algodon", "CottonPro", "12000", 0), ("Hilo dental", "OralB", "18000", 0)]


class Command(BaseCommand):
    help = "Carga usuarios, servicios, inventario y citas de demostración si la base está vacía."

    def add_arguments(self, parser):
        parser.add_argument("--clientes", type=int, default=40)

    @transaction.atomic
    def handle(self, *args, **opts):
        if Usuario.objects.exists():
            self.stdout.write("Carga masiva omitida: la base ya tiene usuarios.")
            return
        clave = make_password("Demo123*")  # un solo hash para todos: hashear 40 veces sería lento a propósito
        Usuario.objects.bulk_create([
            Usuario(name="Admin Demo", email="admin@wilsonmontenegro.com", telefono="3000000001", rol=Rol.ADMINISTRADOR, password=clave),
            Usuario(name="Empleado Demo", email="empleado@wilsonmontenegro.com", telefono="3000000002", rol=Rol.EMPLEADO, password=clave)])
        Usuario.objects.bulk_create([
            Usuario(name=f"Cliente Demo {i}", email=f"cliente{i}@wilsonmontenegro.com", telefono=f"31000000{i % 100:02d}",
                    rol=Rol.CLIENTE, password=clave) for i in range(1, opts["clientes"] + 1)], batch_size=25)
        Cliente.objects.bulk_create([Cliente(usuario=u) for u in Usuario.objects.filter(rol=Rol.CLIENTE)], batch_size=25)

        servicios = [Servicio.objects.create(nombre=n, descripcion=d, costo=Decimal(c)) for n, d, c in SERVICIOS]
        provs = [Proveedor.objects.create(nombre="Dental Andes", contacto="Laura Perez", telefono="6015550101", email="ventas@dentalandes.com", direccion="Bogota"),
                 Proveedor.objects.create(nombre="BioMax Insumos", contacto="Carlos Ruiz", telefono="6015550202", email="contacto@biomax.com", direccion="Medellin")]
        for nombre, marca, precio, ip in PRODUCTOS:
            p = Producto.objects.create(nombre=nombre, marca=marca, precio=Decimal(precio), descripcion="Insumo de consultorio", proveedor=provs[ip])
            Inventario.objects.create(nombre=nombre, stock=50 + len(nombre), precio_unitario=p.precio, nombre_proveedor=provs[ip].nombre,
                                      producto=p, descripcion="Carga masiva de demostracion", ultima_actualizacion=timezone.now(),
                                      estado=EstadoInventario.ACTIVO)

        clientes = list(Cliente.objects.all()[:30])
        estados = [EstadoCita.PENDIENTE, EstadoCita.CONFIRMADA, EstadoCita.ATENDIDA, EstadoCita.CANCELADA]
        base = (timezone.now() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        citas = []
        for i, cliente in enumerate(clientes):
            entrada = (base + timedelta(days=i)).replace(hour=8 + i % 8)
            citas.append(Cita(fecha_entrada=entrada, fecha_salida=entrada + timedelta(hours=1), estado=estados[i % 4],
                              tipo="Consulta", cliente=cliente, servicio=servicios[i % len(servicios)]))
        Cita.objects.bulk_create(citas, batch_size=25)
        self.stdout.write(self.style.SUCCESS("Carga masiva terminada. Login demo: admin@wilsonmontenegro.com / Demo123*"))
