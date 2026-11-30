"""EmailService.java: correos HTML de bienvenida, confirmación (con Google Calendar y .ics) y cancelación."""
import logging
from datetime import timezone as dt_timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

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


def enviar_bienvenida(destino, nombre):
    _enviar(destino, "Bienvenido a Dr. Wilson Montenegro", "emails/bienvenida.html", {"nombre": nombre or "Usuario"})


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


def enviar_confirmacion_cita(cita):
    if not _cita_valida(cita):
        return
    d = _datos_cita(cita)
    titulo = f"Cita odontológica - {d['servicio']}"
    descripcion = (f"Cita odontológica confirmada para {d['nombre']}. Servicio: {d['servicio']}. "
                   f"Fecha: {d['fecha']}. Hora: {d['hora_inicio']} - {d['hora_fin']}.")
    fmt = "%Y%m%dT%H%M%S"
    d["google_url"] = (
        "https://calendar.google.com/calendar/render?action=TEMPLATE"
        f"&text={quote(titulo)}&dates={cita.fecha_entrada.strftime(fmt)}/{cita.fecha_salida.strftime(fmt)}"
        f"&ctz=America%2FBogota&details={quote(descripcion)}&location={quote(UBICACION)}")
    ics = generar_ics(cita, d)
    _enviar(d["email"], "Confirmación de cita odontológica", "emails/confirmacion.html", d,
            adjunto=("cita.ics", ics, "text/calendar"))


def enviar_cancelacion_cita(cita):
    if not _cita_valida(cita):
        return
    d = _datos_cita(cita)
    _enviar(d["email"], "Cancelación de cita odontológica", "emails/cancelacion.html", d)
