"""Lógica de negocio de citas

Reglas: 1) no fechas pasadas, 2) dentro del horario laboral, 3) sin solapamientos, 4) duración fija de 1 hora.
"""

from datetime import datetime, time, timedelta
import re
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Max, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from accounts.models import Cliente
from core.exceptions import BusinessError
from servicios.models import Servicio
from .models import Cita, EstadoCita, Doctor


def _con_relaciones():
    return Cita.objects.select_related("cliente__usuario", "servicio", "doctor")


def _activas_q():
    """PENDIENTE y CONFIRMADA siempre; ATENDIDA y CANCELADA directo al historial"""
    return Q(estado__in=[EstadoCita.PENDIENTE, EstadoCita.CONFIRMADA])


def _ocupadas_q():
    limite_gracia = timezone.now() - timedelta(minutes=10)
    return ~Q(estado=EstadoCita.CANCELADA) | Q(
        estado=EstadoCita.CANCELADA,
        fecha_cancelacion__gt=limite_gracia,
    )


def _inicio_dia(fecha):
    return datetime.combine(fecha, time.min) if fecha else None


def _fin_dia(fecha):
    return datetime.combine(fecha, time(23, 59, 59)) if fecha else None


def _filtrar(qs, cliente_id, servicio_id, desde, hasta, estado, busqueda, buscar_cliente):
    if cliente_id:
        qs = qs.filter(cliente_id=cliente_id)
    if servicio_id:
        qs = qs.filter(servicio_id=servicio_id)
    if desde:
        qs = qs.filter(fecha_entrada__gte=_inicio_dia(desde))
    if hasta:
        qs = qs.filter(fecha_entrada__lte=_fin_dia(hasta))
    if estado:
        qs = qs.filter(estado=estado)
    busqueda = (busqueda or "").strip()
    if busqueda:
        q = Q(servicio__nombre__icontains=busqueda)
        if buscar_cliente:
            q |= Q(cliente__usuario__name__icontains=busqueda) | Q(cliente__usuario__email__icontains=busqueda)
        qs = qs.filter(q)
    return qs.order_by("-fecha_entrada")


# ── Consultas ───────────────────────────────────────────────────────
def buscar_activas(cliente_id=None, servicio_id=None, desde=None, hasta=None, estado=None, busqueda="", usuario_id=None):
    """Citas activas. Con `usuario_id` se limita a las de ese cliente (portal del cliente)."""
    qs = _con_relaciones().filter(_activas_q())
    if usuario_id is not None:
        qs = qs.filter(cliente__usuario_id=usuario_id)
    return _filtrar(qs, cliente_id, servicio_id, desde, hasta, estado, busqueda, usuario_id is None)


def buscar_historial(cliente_id=None, servicio_id=None, desde=None, hasta=None, estado=None, busqueda="", usuario_id=None):
    """Historial: solo ATENDIDA/CANCELADA"""
    qs = _con_relaciones().filter(estado__in=[EstadoCita.ATENDIDA, EstadoCita.CANCELADA])
    if usuario_id is not None:
        qs = qs.filter(cliente__usuario_id=usuario_id)
    return _filtrar(qs, cliente_id, servicio_id, desde, hasta, estado, busqueda, usuario_id is None)


def buscar_bloqueos_agenda(desde, hasta):
    """Citas que actualmente ocupan horario dentro del rango de fechas indicado."""
    return (
        _con_relaciones()
        .filter(fecha_entrada__gte=desde, fecha_entrada__lt=hasta)
        .filter(fecha_salida__isnull=False)
        .filter(_ocupadas_q())
        .order_by("fecha_entrada")
    )


def obtener(id_cita):
    return get_object_or_404(_con_relaciones(), pk=id_cita)


# ── Reglas de negocio ───────────────────────────────────────────────
def calcular_fecha_salida(entrada):
    return entrada + timedelta(hours=1)


def horario_dia(fecha):
    """Devuelve el horario de citas del día o None cuando la clínica está cerrada."""
    if fecha.weekday() == 6:
        return None
    if fecha.weekday() == 5:
        return (
            time.fromisoformat(settings.HORARIO_APERTURA_SABADO),
            time.fromisoformat(settings.HORARIO_CIERRE_SABADO),
        )
    return time.fromisoformat(settings.HORARIO_APERTURA), time.fromisoformat(settings.HORARIO_CIERRE)


def buscar_solapamiento(entrada, salida, excluir_id=None, id_doctor=None):
    """Devuelve la fecha desde la que hay disponibilidad (MAX fecha_salida de las citas que solapan) o None."""
    qs = Cita.objects.filter(
        fecha_entrada__lt=salida,
        fecha_salida__gt=entrada,
    ).filter(_ocupadas_q())
    if excluir_id is not None:
        qs = qs.exclude(pk=excluir_id)
    if id_doctor is not None:
        qs = qs.filter(doctor_id=id_doctor)
    return qs.aggregate(m=Max("fecha_salida"))["m"]


def validar_reglas_agenda(entrada, salida, excluir_id=None, id_doctor=None):
    if entrada < timezone.now():
        raise BusinessError("No es posible agendar una cita en una fecha pasada.")
    if entrada.minute or entrada.second or entrada.microsecond:
        raise BusinessError("Las citas deben iniciar en una hora exacta, por ejemplo, 10:00.")
    horario = horario_dia(entrada.date())
    if horario is None:
        raise BusinessError("No se pueden agendar citas los domingos; la clínica permanece cerrada.")
    apertura, cierre = horario
    cierre_dia = datetime.combine(entrada.date(), cierre)
    if salida.date() != entrada.date() or salida > cierre_dia:
        hora_cierre = cierre.strftime("%I:%M %p").lstrip("0")
        raise BusinessError(
            f"La cita terminaría después del horario de atención, que finaliza a las {hora_cierre}."
        )
    apertura_dia = datetime.combine(entrada.date(), apertura)
    if entrada < apertura_dia or salida > cierre_dia:
        raise BusinessError(
            "Las citas solo pueden agendarse dentro del horario laboral "
            f"({apertura.strftime('%I:%M %p').lstrip('0')} a {cierre.strftime('%I:%M %p').lstrip('0')})."
        )
    disponible = buscar_solapamiento(entrada, salida, excluir_id, id_doctor)
    if disponible:
        raise BusinessError(
            f"Esta hora esta ocupada. Disponible desde: {disponible:%d/%m/%Y} "
            f"{disponible.strftime('%I:%M %p').lstrip('0')}"
        )


def _bloquear_dia(entrada):
    """Serializa agendamientos del mismo día (equivalente al aislamiento SERIALIZABLE de Java).
    En MySQL/InnoDB el SELECT ... FOR UPDATE bloquea el rango; en SQLite se ignora."""
    list(Cita.objects.select_for_update().filter(fecha_entrada__date=entrada.date()).values_list("pk", flat=True))


def _servicio(id_servicio):
    try:
        return Servicio.objects.get(pk=id_servicio)
    except Servicio.DoesNotExist:
        raise BusinessError("Servicio no encontrado.")


def _cliente(id_cliente):
    try:
        return Cliente.objects.get(pk=id_cliente)
    except Cliente.DoesNotExist:
        raise BusinessError("Cliente no encontrado.")


def _doctor(id_doctor, permitir_inactivo=False):
    """Obtiene un doctor por ID, validando que exista y esté activo."""
    try:
        doctor = Doctor.objects.get(pk=id_doctor)
        if not doctor.activo and not permitir_inactivo:
            raise BusinessError("El doctor seleccionado no está activo.")
        return doctor
    except Doctor.DoesNotExist:
        raise BusinessError("Doctor no encontrado.")


# ── Crear / actualizar / eliminar ───────────────────────────────────
@transaction.atomic
def agendar(fecha_entrada, id_servicio, id_cliente, estado=None, id_doctor=None):
    _bloquear_dia(fecha_entrada)
    doctor = _doctor(id_doctor)
    if not doctor.servicios.filter(pk=id_servicio).exists():
        raise BusinessError("El doctor seleccionado no atiende el servicio indicado.")
    salida = calcular_fecha_salida(fecha_entrada)
    validar_reglas_agenda(fecha_entrada, salida, None, doctor.pk)
    cliente = _cliente(id_cliente)
    servicio = _servicio(id_servicio)
    cita = Cita(fecha_entrada=fecha_entrada, fecha_salida=salida)
    cita.cliente = cliente
    cita.servicio = servicio
    cita.doctor = doctor
    if estado:
        cita.estado = estado
    if cita.estado == EstadoCita.CANCELADA:
        cita.fecha_cancelacion = timezone.now()
    cita.save()
    # Si se crea directamente con un estado final, notificar en este mismo flujo.
    from core import emails

    if cita.estado == EstadoCita.CONFIRMADA:
        emails.enviar_confirmacion_cita(cita)
        emails.enviar_aviso_confirmacion_equipo(cita)
    elif cita.estado == EstadoCita.CANCELADA:
        emails.enviar_cancelacion_cita(cita)
        emails.enviar_aviso_cancelacion_equipo(cita)
    return cita


def agendar_como_cliente(fecha_entrada, id_servicio, usuario_id, id_doctor):
    """El cliente nunca elige el estado (siempre PENDIENTE) y NO se envía correo al crear."""
    cliente = Cliente.objects.filter(usuario_id=usuario_id).first()
    if not cliente:
        raise BusinessError("Cliente no encontrado.")
    return agendar(fecha_entrada, id_servicio, cliente.pk, EstadoCita.PENDIENTE, id_doctor)


def actualizar(id_cita, fecha_entrada, id_servicio, id_cliente, estado, id_doctor=None):
    """Admin/empleado. Correo solo en transición hacia CONFIRMADA o CANCELADA."""
    with transaction.atomic():
        _bloquear_dia(fecha_entrada)
        cita = obtener(id_cita)
        doctor = _doctor(id_doctor, permitir_inactivo=(id_doctor == cita.doctor_id))
        anterior = cita.estado
        salida = calcular_fecha_salida(fecha_entrada)
        validar_reglas_agenda(fecha_entrada, salida, id_cita, doctor.pk)
        cita.fecha_entrada, cita.fecha_salida = fecha_entrada, salida
        if id_servicio:
            cita.servicio = _servicio(id_servicio)
        if id_cliente:
            cita.cliente = _cliente(id_cliente)
        cita.doctor = doctor
        if estado:
            cita.estado = estado
        if anterior != EstadoCita.CANCELADA and cita.estado == EstadoCita.CANCELADA:
            cita.fecha_cancelacion = timezone.now()
        elif cita.estado != EstadoCita.CANCELADA:
            cita.fecha_cancelacion = None
        cita.save()
    # El correo se envía fuera de la transacción: un fallo SMTP no debe revertir la cita.
    from core import emails

    if anterior != EstadoCita.CONFIRMADA and cita.estado == EstadoCita.CONFIRMADA:
        emails.enviar_confirmacion_cita(cita)
        emails.enviar_aviso_confirmacion_equipo(cita)
    if anterior != EstadoCita.CANCELADA and cita.estado == EstadoCita.CANCELADA:
        emails.enviar_cancelacion_cita(cita)
        emails.enviar_aviso_cancelacion_equipo(cita)
    return cita


def validar_propietario(cita, usuario_id):
    if usuario_id is None:
        raise PermissionDenied("Usuario no autenticado.")
    if not cita or not cita.cliente or not cita.cliente.usuario_id or cita.cliente.usuario_id != usuario_id:
        raise PermissionDenied("No tienes permiso sobre esta cita.")


@transaction.atomic
def actualizar_como_cliente(id_cita, fecha_entrada, id_servicio, usuario_id, id_doctor):
    """Tras editar, la cita vuelve a PENDIENTE para revisión. Sin correo."""
    _bloquear_dia(fecha_entrada)
    cita = obtener(id_cita)
    validar_propietario(cita, usuario_id)
    doctor = _doctor(id_doctor, permitir_inactivo=(id_doctor == cita.doctor_id))
    salida = calcular_fecha_salida(fecha_entrada)
    validar_reglas_agenda(fecha_entrada, salida, id_cita, doctor.pk)
    cita.fecha_entrada, cita.fecha_salida = fecha_entrada, salida
    cita.estado = EstadoCita.PENDIENTE
    if id_servicio:
        cita.servicio = _servicio(id_servicio)
    cita.doctor = doctor
    cita.save()
    return cita


def eliminar(id_cita):
    obtener(id_cita).delete()


def _marcar_cancelada(cita):
    if cita.estado not in (EstadoCita.PENDIENTE, EstadoCita.CONFIRMADA):
        raise BusinessError("Esta cita no se puede cancelar.")
    cita.estado = EstadoCita.CANCELADA
    cita.fecha_cancelacion = timezone.now()
    cita.save(update_fields=["estado", "fecha_cancelacion"])
    from core import emails

    emails.enviar_cancelacion_cita(cita)
    emails.enviar_aviso_cancelacion_equipo(cita)
    return cita


def cancelar_como_cliente(id_cita, usuario_id):
    """PENDIENTE: sin restricción. CONFIRMADA: hasta 2 horas antes. ATENDIDA/CANCELADA: no se puede."""
    cita = obtener(id_cita)
    validar_propietario(cita, usuario_id)
    if cita.estado == EstadoCita.CONFIRMADA:
        if timezone.now() > cita.fecha_entrada - timedelta(hours=2):
            raise BusinessError(
                "Solo se puede cancelar una cita hasta 2 horas antes de la cita, cualquier duda contacte al 318 5377946.")
    cita = _marcar_cancelada(cita)
    return cita

def cancelar_como_staff(id_cita):
    """Administrador o empleado: cancela la cita de cualquier paciente, sin la regla de 2 horas."""
    return _marcar_cancelada(obtener(id_cita))


# ── Doctores ─────────────────────────────────────────────────────────
def listar_doctores(activos=True):
    """Lista todos los doctores, opcionalmente filtrando solo activos."""
    qs = Doctor.objects.all()
    if activos:
        qs = qs.filter(activo=True)
    return qs.exclude(email="doctor-historico@local.invalid").order_by("apellido", "nombre")


def buscar_doctores(search="", servicio_id=None, activo=None, verificado=None):
    """Filtra el listado de doctores por texto, servicio, estado y correo verificado."""
    qs = listar_doctores(activos=False).prefetch_related("servicios")
    search = (search or "").strip()
    if search:
        qs = qs.filter(
            Q(nombre__icontains=search) | Q(apellido__icontains=search)
            | Q(email__icontains=search) | Q(telefono__icontains=search)
            | Q(rethus__icontains=search)
        )
    if servicio_id:
        qs = qs.filter(servicios__pk=servicio_id)
    if activo in ("true", "false"):
        qs = qs.filter(activo=(activo == "true"))
    if verificado in ("true", "false"):
        qs = qs.filter(email_verificado=(verificado == "true"))
    return qs.distinct().order_by("apellido", "nombre")


def obtener_doctor(id_doctor):
    """Obtiene un doctor por ID."""
    return get_object_or_404(Doctor, pk=id_doctor)


def reenviar_verificacion_doctor(id_doctor, request):
    doctor = obtener_doctor(id_doctor)
    if doctor.email_verificado and doctor.bienvenida_enviada:
        return None

    from core.emails import enviar_bienvenida_doctor, enviar_verificacion_doctor

    if doctor.email_verificado:
        enviado = enviar_bienvenida_doctor(doctor)
        if enviado:
            doctor.bienvenida_enviada = True
            doctor.save(update_fields=["bienvenida_enviada", "updated_at"])
        return enviado
    return enviar_verificacion_doctor(doctor, request)


@transaction.atomic
def crear_doctor(nombre, apellido, email, telefono=None, servicio_ids=(), rethus=None, activo=True):
    """Crea un nuevo doctor."""
    nombre = (nombre or "").strip()
    apellido = (apellido or "").strip()
    email = (email or "").strip().lower()
    nombre, apellido, telefono, servicio_ids, rethus = _validar_datos_doctor(
        nombre, apellido, telefono, servicio_ids, rethus
    )
    if not nombre or not apellido or not email:
        raise BusinessError("Nombre, apellido y correo son obligatorios.")
    if Doctor.objects.filter(email=email).exists():
        raise BusinessError("Ya existe un doctor con ese email.")
    doctor = Doctor(
        nombre=nombre,
        apellido=apellido,
        email=email,
        telefono=telefono,
        rethus=rethus,
        activo=activo,
        email_verificado=False,
        bienvenida_enviada=False,
    )
    doctor.save()
    doctor.servicios.set(servicio_ids)
    return doctor


@transaction.atomic
def actualizar_doctor(id_doctor, nombre, apellido, email, telefono=None, servicio_ids=(), rethus=None, activo=True):
    """Actualiza un doctor existente."""
    doctor = obtener_doctor(id_doctor)
    nombre = (nombre or "").strip()
    apellido = (apellido or "").strip()
    email = (email or "").strip().lower()
    nombre, apellido, telefono, servicio_ids, rethus = _validar_datos_doctor(
        nombre, apellido, telefono, servicio_ids, rethus, id_doctor
    )
    if not nombre or not apellido or not email:
        raise BusinessError("Nombre, apellido y correo son obligatorios.")
    if Doctor.objects.filter(email=email).exclude(pk=id_doctor).exists():
        raise BusinessError("Ya existe otro doctor con ese email.")
    email_cambio = doctor.email.lower() != email.lower()
    doctor.nombre = nombre
    doctor.apellido = apellido
    doctor.email = email
    if email_cambio:
        doctor.email_verificado = False
        doctor.bienvenida_enviada = False
    doctor.telefono = telefono
    doctor.rethus = rethus
    doctor.activo = activo
    doctor.save()
    doctor.servicios.set(servicio_ids)
    return doctor


def _validar_datos_doctor(nombre, apellido, telefono, servicio_ids, rethus, id_doctor=None):
    nombre = (nombre or "").strip()
    apellido = (apellido or "").strip()
    telefono = (telefono or "").strip()
    patron_nombre = r"[^\W\d_]+(?:[ '\u2019-][^\W\d_]+)*"
    if not re.fullmatch(patron_nombre, nombre, re.UNICODE):
        raise BusinessError("El nombre solo puede contener letras, espacios, guiones o apóstrofes.")
    if not re.fullmatch(patron_nombre, apellido, re.UNICODE):
        raise BusinessError("El apellido solo puede contener letras, espacios, guiones o apóstrofes.")
    if telefono and not re.fullmatch(r"\+?[0-9][0-9\s()-]{5,19}", telefono):
        raise BusinessError("El teléfono debe contener solo números y símbolos telefónicos.")
    if len(re.sub(r"\D", "", telefono)) > 10:
        raise BusinessError("El teléfono del doctor no puede tener más de 10 dígitos.")
    try:
        ids = list(dict.fromkeys(int(value) for value in servicio_ids if str(value).strip()))
    except (TypeError, ValueError):
        raise BusinessError("Selecciona servicios válidos para el doctor.")
    if not ids:
        raise BusinessError("Selecciona al menos un servicio para el doctor.")
    if Servicio.objects.filter(pk__in=ids).count() != len(ids):
        raise BusinessError("Uno de los servicios seleccionados ya no existe.")
    rethus = (rethus or "").strip() or None
    qs = Doctor.objects.filter(rethus=rethus).exclude(pk=id_doctor) if rethus else Doctor.objects.none()
    if qs.exists():
        raise BusinessError("Ya existe un doctor con ese número de ReTHUS.")
    return nombre, apellido, telefono or None, ids, rethus


@transaction.atomic
def cambiar_estado_doctor(id_doctor):
    doctor = obtener_doctor(id_doctor)
    doctor.activo = not doctor.activo
    doctor.save(update_fields=["activo"])
    return doctor


@transaction.atomic
def eliminar_doctor(id_doctor):
    """Elimina un doctor si no tiene citas asociadas."""
    doctor = obtener_doctor(id_doctor)
    if doctor.email == "doctor-historico@local.invalid":
        raise BusinessError("El registro histórico del sistema no se puede eliminar.")
    relacionadas = Cita.objects.filter(doctor=doctor)
    if relacionadas.exclude(estado=EstadoCita.CANCELADA).exists():
        raise BusinessError("No se puede eliminar: primero cancela o elimina todas las citas activas o atendidas de este doctor.")
    if relacionadas.exists():
        historico, _ = Doctor.objects.get_or_create(
            email="doctor-historico@local.invalid",
            defaults={
                "nombre": "Doctor", "apellido": "histórico (sin asignar)", "activo": False,
                "email_verificado": False, "bienvenida_enviada": False,
            },
        )
        relacionadas.update(doctor=historico)
    doctor.delete()


@transaction.atomic
def restaurar(id_cita):
    """Devuelve una cita ATENDIDA o CANCELADA al listado activo como PENDIENTE.

    Si la cita sigue en el futuro se revalidan las reglas de agenda; si ya pasó
    (p. ej. marcada ATENDIDA por error) solo se comprueba que no choque con
    otra cita activa en el mismo horario.
    """
    cita = obtener(id_cita)
    if cita.estado not in (EstadoCita.ATENDIDA, EstadoCita.CANCELADA):
        raise BusinessError("Solo se pueden restaurar citas atendidas o canceladas.")
    if not cita.fecha_entrada or not cita.fecha_salida:
        raise BusinessError("La cita no tiene fechas válidas para restaurarse.")
    _bloquear_dia(cita.fecha_entrada)
    if cita.estado == EstadoCita.CANCELADA:
        cita_agendada = (
            Cita.objects.filter(
                _activas_q(),
                fecha_entrada__lt=cita.fecha_salida,
                fecha_salida__gt=cita.fecha_entrada,
            )
            .exclude(pk=cita.pk)
            .exists()
        )
        if cita_agendada:
            raise BusinessError("Ya hay una cita agendada, no se puede restaurar")
    if cita.fecha_entrada >= timezone.now():
        validar_reglas_agenda(cita.fecha_entrada, cita.fecha_salida, cita.pk, cita.doctor_id)
    else:
        choque = (
            Cita.objects.filter(_activas_q(), doctor_id=cita.doctor_id,
                                fecha_entrada__lt=cita.fecha_salida, fecha_salida__gt=cita.fecha_entrada)
            .exclude(pk=cita.pk)
            .aggregate(m=Max("fecha_salida"))["m"]
        )
        if choque:
            raise BusinessError(
                f"Esta hora esta ocupada. Disponible desde: {choque:%d/%m/%Y} "
                f"{choque.strftime('%I:%M %p').lstrip('0')}"
            )
    cita.estado = EstadoCita.PENDIENTE
    cita.fecha_cancelacion = None
    cita.save(update_fields=["estado", "fecha_cancelacion"])
    return cita
