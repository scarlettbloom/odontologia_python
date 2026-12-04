"""EmailService.java: correos HTML de bienvenida, confirmación (con Google Calendar y .ics) y cancelación."""
import logging
from datetime import timezone as dt_timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.db.models import Q
from django.template.loader import render_to_string
from django.urls import reverse

from allauth.account.models import EmailAddress
from accounts.models import EstadoUsuario, Rol, Usuario

log = logging.getLogger(__name__)
BOGOTA = ZoneInfo("America/Bogota")
UBICACION = "Dr. Wilson Montenegro - Consultorio odontológico"


def _enviar(destino, asunto, plantilla, contexto, adjunto=None):
    """Un fallo SMTP nunca debe romper el flujo de negocio: se registra y se continúa."""
    if not destino or not destino.strip():
        return False
    try:
        html = render_to_string(plantilla, {**contexto, "CONTACTO": settings.CONTACTO})
        msg = EmailMultiAlternatives(asunto, "Ver este correo en un cliente compatible con HTML.",
                                     settings.DEFAULT_FROM_EMAIL, [destino])
        msg.attach_alternative(html, "text/html")
        if adjunto:
            msg.attach(*adjunto)
        msg.send()
        return True
    except Exception:  # noqa: BLE001
        log.exception("No se pudo enviar el correo '%s' a %s", asunto, destino)
        return False


def enviar_bienvenida_usuario(destino, nombre, rol, password_url=None):
    contexto = {"nombre": nombre or "Usuario"}
    if rol == Rol.CLIENTE:
        return _enviar(
            destino,
            "Tu cuenta fue creada correctamente",
            "emails/bienvenida.html",
            contexto,
        )

    if not password_url:
        raise ValueError("El correo de bienvenida del equipo requiere un enlace seguro.")
    contexto.update({"rol": Rol(rol).label, "email": destino})
    contexto["password_url"] = password_url
    return _enviar(
        destino,
        "Tu cuenta fue creada correctamente",
        "emails/bienvenida_usuario.html",
        contexto,
    )


def enviar_restablecimiento_contrasena(destino, nombre, password_url):
    return _enviar(
        destino,
        "Restablece la contraseña de tu cuenta",
        "emails/restablecimiento_contrasena.html",
        {"nombre": nombre or "Usuario", "password_url": password_url},
    )


def enviar_verificacion_doctor(doctor, request):
    token = signing.dumps(
        {"doctor_id": doctor.pk, "email": doctor.email},
        salt="citas.verificar_email_doctor",
    )
    url = request.build_absolute_uri(
        reverse("doctor_verificar_email", kwargs={"token": token})
    )
    return _enviar(
        doctor.email,
        "Verifica el correo del equipo odontológico",
        "emails/verificacion_doctor.html",
        {"nombre": doctor.nombre_completo, "url_verificacion": url},
    )


def enviar_bienvenida_doctor(doctor):
    return _enviar(
        doctor.email,
        "Bienvenido al equipo odontológico",
        "emails/bienvenida_doctor.html",
        {"nombre": doctor.nombre_completo, "rol": "Doctores", "email": doctor.email},
    )


def _correo_usuario_verificado(usuario):
    return EmailAddress.objects.filter(
        user=usuario,
        email__iexact=usuario.email,
        verified=True,
    ).exists()


def _cita_valida(cita):
    return bool(cita and cita.cliente and cita.cliente.usuario and cita.cliente.usuario.email
                and cita.fecha_entrada and cita.fecha_salida)


def _datos_cita(cita):
    usuario = cita.cliente.usuario
    servicio = cita.servicio.nombre if cita.servicio else "Consulta odontológica"
    return {
        "nombre": usuario.name, "email": usuario.email, "servicio": servicio,
        "doctor": cita.doctor.nombre_completo if cita.doctor else "Por asignar",
        "fecha": cita.fecha_entrada.strftime("%d/%m/%Y"),
        "hora_inicio": cita.fecha_entrada.strftime("%I:%M %p").lstrip("0"),
        "hora_fin": cita.fecha_salida.strftime("%I:%M %p").lstrip("0"),
        "cita": cita,
    }


def _destinatarios_equipo(cita):
    empleados = Usuario.objects.filter(
        rol=Rol.EMPLEADO,
    ).filter(
        Q(estado=EstadoUsuario.ACTIVO) | Q(estado__isnull=True),
    ).exclude(email="")
    destinatarios = {
        empleado.email
        for empleado in empleados
        if _correo_usuario_verificado(empleado)
    }
    if cita.doctor and cita.doctor.email_verificado:
        destinatarios.add(cita.doctor.email)
    return sorted(destinatarios)


def _utc(dt):
    return dt.replace(tzinfo=BOGOTA).astimezone(dt_timezone.utc)


def generar_ics(cita, datos):
    def fmt(dt):
        return _utc(dt).strftime("%Y%m%dT%H%M%SZ")

    descripcion = (f"Cita odontológica para {datos['nombre']}. Servicio: {datos['servicio']}. "
                   f"Fecha: {datos['fecha']}. Hora: {datos['hora_inicio']} - {datos['hora_fin']}.")
    lineas = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Dr. Wilson Montenegro//Odontologia//ES", "METHOD:PUBLISH",
        "BEGIN:VEVENT", f"UID:cita-{cita.pk}@wilsonmontenegro.com", f"DTSTAMP:{fmt(cita.fecha_entrada)}",
        f"DTSTART:{fmt(cita.fecha_entrada)}", f"DTEND:{fmt(cita.fecha_salida)}",
        f"SUMMARY:Cita odontológica - {datos['servicio']}", f"DESCRIPTION:{descripcion}",
        f"LOCATION:{UBICACION}", "END:VEVENT", "END:VCALENDAR",
    ]
    return "\r\n".join(lineas) + "\r\n"


def _datos_calendario(cita, datos):
    titulo = f"Cita odontológica - {datos['servicio']}"
    descripcion = (f"Cita odontológica confirmada para {datos['nombre']}. Servicio: {datos['servicio']}. "
                  f"Fecha: {datos['fecha']}. Hora: {datos['hora_inicio']} - {datos['hora_fin']}.")
    fmt = "%Y%m%dT%H%M%S"
    datos["google_url"] = (
        "https://calendar.google.com/calendar/render?action=TEMPLATE"
        f"&text={quote(titulo)}&dates={cita.fecha_entrada.strftime(fmt)}/{cita.fecha_salida.strftime(fmt)}"
        f"&ctz=America%2FBogota&details={quote(descripcion)}&location={quote(UBICACION)}")
    return ("cita.ics", generar_ics(cita, datos), "text/calendar")


def enviar_confirmacion_cita(cita):
    if not _cita_valida(cita):
        return
    if not _correo_usuario_verificado(cita.cliente.usuario):
        return
    d = _datos_cita(cita)
    adjunto = _datos_calendario(cita, d)
    _enviar(d["email"], "Confirmación de cita odontológica", "emails/confirmacion.html", d,
            adjunto=adjunto)


def enviar_aviso_confirmacion_equipo(cita):
    if not _cita_valida(cita):
        return
    d = _datos_cita(cita)
    adjunto = _datos_calendario(cita, d)
    for destino in _destinatarios_equipo(cita):
        _enviar(
            destino,
            "Cita confirmada para un cliente",
            "emails/confirmacion_equipo.html",
            d,
            adjunto=adjunto,
        )


def enviar_cancelacion_cita(cita):
    if not _cita_valida(cita):
        return
    if not _correo_usuario_verificado(cita.cliente.usuario):
        return
    d = _datos_cita(cita)
    _enviar(d["email"], "Cancelación de cita odontológica", "emails/cancelacion.html", d)


def enviar_aviso_cancelacion_equipo(cita):
    if not _cita_valida(cita):
        return
    d = _datos_cita(cita)
    for destino in _destinatarios_equipo(cita):
        _enviar(
            destino,
            "Un cliente canceló una cita odontológica",
            "emails/cancelacion_equipo.html",
            d,
        )
