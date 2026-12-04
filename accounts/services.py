"""Lógica de negocio de usuarios: AuthService + UsuarioService de Spring."""
import hashlib
import re
from datetime import datetime, time

from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from allauth.account.models import EmailAddress

from citas.models import Cita
from core.exceptions import BusinessError

from .models import Cliente, EstadoUsuario, Rol, Usuario

SOLO_LETRAS = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ ]+$")
SOLO_DIGITOS = re.compile(r"^[0-9]{10}$")


def _validar_nombre(nombre):
    nombre = (nombre or "").strip()
    if not nombre:
        raise BusinessError("El nombre es obligatorio.")
    if not SOLO_LETRAS.fullmatch(nombre):
        raise BusinessError("El nombre solo puede contener letras y espacios, sin números ni símbolos.")
    return nombre


def _validar_telefono(telefono):
    telefono = (telefono or "").strip()
    if not telefono:
        raise BusinessError("El teléfono es obligatorio.")
    if not SOLO_DIGITOS.fullmatch(telefono):
        raise BusinessError("El teléfono debe tener exactamente 10 números, sin letras ni símbolos.")
    return telefono


def _registrar_correo_allauth(usuario):
    return EmailAddress.objects.get_or_create(
        user=usuario,
        email=usuario.email.lower(),
        defaults={"primary": True, "verified": False},
    )[0]


def enviar_verificacion_email(usuario, request):
    correo = _registrar_correo_allauth(usuario)
    if correo.verified:
        return False
    email_hash = hashlib.sha256(usuario.email.lower().encode()).hexdigest()
    limite = f"verificar-correo-cuenta:{email_hash}"
    if not cache.add(limite, True, timeout=60):
        return False
    correo.send_confirmation(request, signup=True)
    return True


def correo_verificado(usuario):
    return EmailAddress.objects.filter(
        user=usuario,
        email__iexact=usuario.email,
        verified=True,
    ).exists()


def correo_verificado_o_no_requerido(usuario):
    if usuario.rol in (Rol.EMPLEADO, Rol.ADMINISTRADOR):
        return True
    return correo_verificado(usuario)


@transaction.atomic
def registrar_cliente(nombre, apellido, email, telefono, password):
    if Usuario.objects.filter(email__iexact=email).exists():
        raise BusinessError("Ya existe una cuenta con ese correo.")
    usuario = Usuario(
        name=f"{nombre} {apellido}".strip(), apellido=apellido, email=email, telefono=telefono, rol=Rol.CLIENTE
    )
    usuario.set_password(password)
    usuario.save()
    _registrar_correo_allauth(usuario)
    Cliente.objects.create(usuario=usuario)
    return usuario


# ── Administración de usuarios ──────────────────────────────────────
def buscar_con_filtros(search="", rol=None, estado=None, fecha_desde=None, fecha_hasta=None):
    qs = Usuario.objects.all().order_by("-id")
    search = (search or "").strip()
    if search:
        qs = qs.filter(Q(name__icontains=search) | Q(email__icontains=search) | Q(telefono__icontains=search))
    if rol:
        qs = qs.filter(rol=rol)
    if estado:
        qs = qs.filter(estado=estado)
    if fecha_desde:
        qs = qs.filter(created_at__gte=datetime.combine(fecha_desde, time.min))
    if fecha_hasta:
        qs = qs.filter(created_at__lte=datetime.combine(fecha_hasta, time(23, 59, 59)))
    return qs


@transaction.atomic
def crear(nombre, email, telefono, rol, password):
    nombre = _validar_nombre(nombre)
    telefono = _validar_telefono(telefono)
    if Usuario.objects.filter(email__iexact=email).exists():
        raise BusinessError("Ya existe una cuenta con ese correo.")
    if not password:
        raise BusinessError("La contraseña es obligatoria.")
    usuario = Usuario(name=nombre, email=email, telefono=telefono, rol=rol)
    usuario.set_password(password)
    usuario.save()
    _registrar_correo_allauth(usuario)
    if rol == Rol.CLIENTE:
        Cliente.objects.create(usuario=usuario)
    return usuario


@transaction.atomic
def actualizar(id_usuario, nombre, email, telefono, rol, nueva_password=None):
    nombre = _validar_nombre(nombre)
    telefono = _validar_telefono(telefono)
    usuario = Usuario.objects.get(pk=id_usuario)
    rol_anterior = usuario.rol
    email_cambio = usuario.email.lower() != email.lower()
    if Usuario.objects.filter(email__iexact=email).exclude(pk=id_usuario).exists():
        raise BusinessError("Ya existe otra cuenta con ese correo.")
    if email_cambio:
        EmailAddress.objects.filter(user=usuario, primary=True).update(primary=False)
    usuario.name, usuario.email, usuario.telefono, usuario.rol = nombre, email, telefono, rol
    usuario.apellido = ""
    if nueva_password and nueva_password.strip():
        usuario.set_password(nueva_password)
    usuario.save()
    if rol_anterior in (Rol.EMPLEADO, Rol.ADMINISTRADOR) and rol == Rol.CLIENTE:
        EmailAddress.objects.filter(
            user=usuario,
            email__iexact=usuario.email,
        ).update(verified=False)
    _registrar_correo_allauth(usuario)
    if email_cambio:
        EmailAddress.objects.get_or_create(
            user=usuario,
            email=email.lower(),
            defaults={"primary": True, "verified": False},
        )
    if rol == Rol.CLIENTE:
        Cliente.objects.get_or_create(usuario=usuario)
    return usuario


@transaction.atomic
def actualizar_perfil(usuario, nombre, apellido, email, telefono, nueva_password=None):
    email_cambio = usuario.email.lower() != email.lower()
    if Usuario.objects.filter(email__iexact=email).exclude(pk=usuario.pk).exists():
        raise BusinessError("Ya existe otra cuenta con ese correo.")
    if email_cambio:
        EmailAddress.objects.filter(user=usuario, primary=True).update(primary=False)
    usuario.name = f"{nombre} {apellido}".strip()
    usuario.apellido = apellido
    usuario.email = email
    usuario.telefono = telefono
    if nueva_password:
        usuario.set_password(nueva_password)
    usuario.save()
    if email_cambio:
        correo, creado = EmailAddress.objects.get_or_create(
            user=usuario,
            email=email.lower(),
            defaults={"primary": True, "verified": False},
        )
        if not creado and not correo.primary:
            correo.primary = True
            correo.save(update_fields=["primary"])
    return usuario


@transaction.atomic
def desactivar_cuenta(usuario):
    usuario = Usuario.objects.select_for_update().get(pk=usuario.pk)
    if usuario.rol == Rol.ADMINISTRADOR:
        activos = Usuario.objects.filter(rol=Rol.ADMINISTRADOR).exclude(estado=EstadoUsuario.INACTIVO).count()
        if activos <= 1:
            raise BusinessError("No puedes desactivar la cuenta porque eres el único administrador activo.")
    usuario.estado = EstadoUsuario.INACTIVO
    usuario.desactivada_por_usuario = True
    usuario.save(update_fields=["estado", "desactivada_por_usuario", "updated_at"])
    return usuario


@transaction.atomic
def reactivar_cuenta(usuario):
    if not usuario.desactivada_por_usuario:
        raise BusinessError("Esta cuenta no puede reactivarse desde el inicio de sesión.")
    usuario.estado = EstadoUsuario.ACTIVO
    usuario.desactivada_por_usuario = False
    usuario.save(update_fields=["estado", "desactivada_por_usuario", "updated_at"])
    return usuario


@transaction.atomic
def eliminar(id_usuario):
    usuario = Usuario.objects.get(pk=id_usuario)
    if usuario.rol == Rol.ADMINISTRADOR and Usuario.objects.filter(rol=Rol.ADMINISTRADOR).count() <= 1:
        raise BusinessError("No se puede eliminar el único administrador del sistema.")
    if usuario.rol == Rol.CLIENTE:
        if Cita.objects.filter(cliente__usuario_id=id_usuario).exists():
            raise BusinessError("No se puede eliminar el usuario porque tiene citas relacionadas.")
        Cliente.objects.filter(usuario_id=id_usuario).delete()
    usuario.delete()


@transaction.atomic
def toggle_estado(id_usuario, actor_id):
    usuario = Usuario.objects.get(pk=id_usuario)
    if actor_id == id_usuario and usuario.is_active:
        raise BusinessError("No puedes desactivar tu propia cuenta.")
    if usuario.is_active and usuario.rol == Rol.ADMINISTRADOR:
        activos = Usuario.objects.filter(rol=Rol.ADMINISTRADOR).exclude(estado=EstadoUsuario.INACTIVO).count()
        if activos <= 1:
            raise BusinessError("No se puede desactivar el unico administrador activo del sistema.")
    usuario.estado = EstadoUsuario.INACTIVO if usuario.is_active else EstadoUsuario.ACTIVO
    usuario.desactivada_por_usuario = False
    usuario.save(update_fields=["estado", "desactivada_por_usuario", "updated_at"])
    return usuario
