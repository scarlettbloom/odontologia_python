"""Motor de Claudio: NLU local + herramientas del sistema (+ LLM opcional)."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime

import requests
from django.conf import settings
from django.http import Http404
from django.utils import timezone

from accounts.models import Cliente, Rol
from citas import services as citas_svc
from citas.models import Doctor, EstadoCita
from core.exceptions import BusinessError
from core.utils import fmt_dt_12
from servicios.models import Servicio

from . import intents
from .models import Conversacion, Mensaje

logger = logging.getLogger(__name__)

BIENVENIDA = (
    "¡Hola! Soy **Claudio**, tu asistente virtual de Odontología Dr. Wilson Montenegro. "
    "Puedo ayudarte a:\n"
    "• Consultar servicios y precios\n"
    "• Ver doctores y los servicios que atienden\n"
    "• Agendar una cita\n"
    "• Ver o cancelar tus citas\n"
    "• Guiarte por la plataforma\n"
    "• Darte datos de contacto y horario\n\n"
    "¿En qué te ayudo hoy?"
)


def _rutas_por_rol(rol: str) -> dict:
    if rol == Rol.ADMINISTRADOR:
        return {
            "citas": "/admin/citas",
            "historial": "/admin/historial-citas",
            "dashboard": "/admin/dashboard",
            "servicios": "/servicios",
            "inventario": "/inventario",
            "proveedores": "/admin/proveedores",
            "usuarios": "/admin/usuarios",
            "perfil": "/perfil",
        }
    if rol == Rol.EMPLEADO:
        return {
            "citas": "/empleado/citas",
            "historial": "/empleado/historial-citas",
            "dashboard": "/empleado/dashboard",
            "servicios": "/servicios",
            "inventario": "/inventario",
            "perfil": "/perfil",
        }
    return {
        "citas": "/cliente/citas",
        "historial": "/cliente/historial-citas",
        "perfil": "/perfil",
        "servicios_publicos": "/servicios-publicos",
    }


def obtener_o_crear_conversacion(usuario) -> Conversacion:
    conv = Conversacion.objects.filter(usuario=usuario, activa=True).first()
    if conv:
        return conv
    return Conversacion.objects.create(usuario=usuario, estado={})


def serializar_mensaje(m: Mensaje) -> dict:
    return {
        "id": m.pk,
        "rol": m.rol,
        "contenido": m.contenido,
        "metadata": m.metadata or {},
        "creado_en": m.creado_en.isoformat() if m.creado_en else None,
    }


def historial(usuario, limite=80) -> list[dict]:
    conv = Conversacion.objects.filter(usuario=usuario, activa=True).first()
    if not conv:
        return []
    msgs = list(conv.mensajes.order_by("creado_en")[:limite])
    return [serializar_mensaje(m) for m in msgs]


def abrir_chat(usuario) -> dict:
    """HU-041: abre (o reabre) el chat y garantiza mensaje de bienvenida."""
    conv = obtener_o_crear_conversacion(usuario)
    if not conv.mensajes.exists():
        m = Mensaje.objects.create(
            conversacion=conv,
            rol=Mensaje.Rol.ASISTENTE,
            contenido=BIENVENIDA,
            metadata={"tipo": "bienvenida"},
        )
        return {"conversacion_id": conv.pk, "mensajes": [serializar_mensaje(m)], "nuevo": True}
    return {
        "conversacion_id": conv.pk,
        "mensajes": historial(usuario),
        "nuevo": False,
    }


def reiniciar_conversacion(usuario) -> dict:
    Conversacion.objects.filter(usuario=usuario, activa=True).update(activa=False)
    conv = Conversacion.objects.create(usuario=usuario, estado={})
    m = Mensaje.objects.create(
        conversacion=conv,
        rol=Mensaje.Rol.ASISTENTE,
        contenido=BIENVENIDA,
        metadata={"tipo": "bienvenida"},
    )
    return {"conversacion_id": conv.pk, "mensajes": [serializar_mensaje(m)]}


def _guardar(conv: Conversacion, rol: str, contenido: str, metadata=None) -> Mensaje:
    return Mensaje.objects.create(
        conversacion=conv,
        rol=rol,
        contenido=contenido,
        metadata=metadata or {},
    )


def _fmt_precio(valor) -> str:
    try:
        return f"${valor:,.0f}".replace(",", ".")
    except Exception:
        return f"${valor}"


def herramienta_servicios(busqueda: str = "") -> str:
    qs = Servicio.objects.order_by("nombre")
    if busqueda:
        qs = qs.filter(nombre__icontains=busqueda) | qs.filter(descripcion__icontains=busqueda)
    servicios = list(qs[:30])
    if not servicios:
        return "No encontré servicios registrados que coincidan con tu búsqueda."
    lineas = ["Estos son los servicios odontológicos disponibles:\n"]
    for i, s in enumerate(servicios, 1):
        desc = (s.descripcion or "Sin descripción").strip()
        if len(desc) > 140:
            desc = desc[:137] + "…"
        lineas.append(f"{i}. **{s.nombre}** — {_fmt_precio(s.costo)}\n   {desc}")
    lineas.append("\nSi quieres agendar, dime por ejemplo: «Agéndame una limpieza mañana a las 10 AM».")
    return "\n".join(lineas)


def herramienta_doctores() -> str:
    doctores = Doctor.objects.filter(activo=True).prefetch_related("servicios").order_by("apellido", "nombre")
    lineas = ["Doctores activos y los servicios que atienden:\n"]
    for doctor in doctores:
        servicios = list(doctor.servicios.all())
        if servicios:
            lista = ", ".join(servicio.nombre for servicio in servicios)
            lineas.append(f"• **{doctor.nombre_completo}**: {lista}")
    if len(lineas) == 1:
        return "Todavía no hay doctores activos con servicios registrados."
    return "\n".join(lineas)


def _guia_chatbot(usuario) -> str:
    extra = ""
    if usuario.rol == Rol.CLIENTE:
        extra = "• **Mis citas**: te muestro las citas activas de tu cuenta.\n"
    elif _es_staff(usuario):
        extra = (
            "• Como administrador o empleado puedes **cancelar y actualizar cualquier cita**, "
            "no solo las tuyas.\n"
        )
    return (
        "Así se usa este chat:\n"
        "• **Agendar cita**: abre el agendamiento y te pide los datos uno por uno.\n"
        "• **Cómo agendar**: explica los pasos. No lista pacientes; eso solo pasa al agendar.\n"
        "• **Cancelar cita**: anula una cita ya registrada.\n"
        "• **Actualizar cita**: cambia el servicio o la fecha de una cita.\n"
        "• **Cancelar**: detiene lo que estemos haciendo ahora, sin modificar citas.\n"
        "• **Servicios**: lista tratamientos y precios.\n"
        "• **Contacto**: teléfono, correo, dirección y horario.\n"
        f"{extra}"
        "También puedes escribir con tus palabras, por ejemplo: "
        "«agéndame una limpieza mañana a las 10 AM».\n\n"
        f"Horario de citas: lunes a viernes {settings.HORARIO_APERTURA}–{settings.HORARIO_CIERRE}, "
        f"sábados {settings.HORARIO_APERTURA_SABADO}–{settings.HORARIO_CIERRE_SABADO}, domingos cerrado. "
        "Cada cita dura 1 hora."
    )


def _guia_como_agendar(usuario) -> str:
    if _es_staff(usuario):
        return (
            "Para agendar una cita conmigo:\n"
            "1. Pulsa **Agendar cita** o escribe «quiero agendar una cita».\n"
            "2. Elige el paciente por ID, nombre o correo. Ahí sí te muestro el listado.\n"
            "3. Elige el servicio y el doctor que lo atiende.\n"
            "4. Indica la fecha y la hora, por ejemplo «mañana a las 10 AM».\n"
            "5. Confirma con **sí**.\n\n"
            "Esta explicación no lista pacientes. "
            "Si quieres salir a mitad del proceso, pulsa **Cancelar**."
        )
    return (
        "Para agendar una cita conmigo:\n"
        "1. Pulsa **Agendar cita** o escribe «quiero agendar una cita».\n"
        "2. Elige el servicio por número o por nombre.\n"
        "3. Elige uno de los doctores que atiende ese servicio.\n"
        "4. Indica la fecha y la hora, por ejemplo «mañana a las 10 AM».\n"
        "5. Confirma con **sí**.\n\n"
        "La cita queda pendiente de revisión. "
        "Si quieres salir a mitad del proceso, pulsa **Cancelar**."
    )


def herramienta_navegacion(usuario, tema: str = "") -> str:
    tema_n = intents._normalizar(tema)
    if "cancel" in tema_n and "accion" not in tema_n:
        if _es_staff(usuario):
            return (
                "Para cancelar una cita escribe «cancelar cita» o pulsa **Cancelar cita**.\n"
                "Te muestro las citas activas con ID, nombre y correo. "
                "Como administrador o empleado puedes cancelar la cita de cualquier paciente.\n\n"
                "El botón **Cancelar** solo detiene la acción actual del chat."
            )
        return (
            "Para cancelar una cita escribe «cancelar cita» o pulsa **Cancelar cita** "
            "y elige el ID de una cita tuya.\n"
            "Las citas **confirmadas** solo se pueden cancelar hasta 2 horas antes.\n\n"
            "El botón **Cancelar** solo detiene la acción actual del chat y no anula la cita."
        )
    if "actualiz" in tema_n or "modific" in tema_n or "reprogram" in tema_n:
        if _es_staff(usuario):
            return (
                "Para actualizar una cita pulsa **Actualizar cita**.\n"
                "Puedes cambiar servicio y fecha de cualquier paciente. "
                "Indica el ID y luego el dato nuevo, por ejemplo «mañana a las 11»."
            )
        return (
            "Para actualizar una cita tuya pulsa **Actualizar cita**.\n"
            "Puedes cambiar el servicio o la fecha. "
            "Al guardar, la cita vuelve a quedar pendiente de revisión."
        )
    if any(k in tema_n for k in ("agend", "reserv", "cita")):
        return _guia_como_agendar(usuario)
    if "servic" in tema_n:
        return "Pídeme «muéstrame los servicios» o pulsa **Servicios** y te listo nombre y precio."
    if "perfil" in tema_n or "cuenta" in tema_n:
        return "Tu perfil se edita en la opción de perfil de la plataforma. Desde aquí puedo ayudarte con citas, servicios y contacto."
    if "contacto" in tema_n or "horario" in tema_n:
        return herramienta_contacto()
    return _guia_chatbot(usuario)


def herramienta_contacto() -> str:
    c = settings.CONTACTO
    return (
        "Datos de contacto de la clínica:\n"
        f"• Teléfono / WhatsApp: {c['telefono']}\n"
        f"• Correo: {c['email']}\n"
        f"• Dirección: {c['direccion']}\n"
        f"• Horario de atención: lunes a viernes {settings.HORARIO_APERTURA}–{settings.HORARIO_CIERRE}, "
        f"sábados {settings.HORARIO_APERTURA_SABADO}–{settings.HORARIO_CIERRE_SABADO}, domingos cerrado "
        "(cada cita dura 1 hora)"
    )


def herramienta_mis_citas(usuario) -> str:
    if usuario.rol != Rol.CLIENTE:
        rutas = _rutas_por_rol(usuario.rol)
        return (
            "Como personal interno puedes revisar todas las citas en el módulo de Citas "
            f"({rutas['citas']}). Si eres paciente, usa una cuenta de cliente para ver «mis citas»."
        )
    citas = list(citas_svc.buscar_activas(usuario_id=usuario.pk)[:10])
    if not citas:
        return "No tienes citas activas. ¿Quieres que te ayude a agendar una?"
    lineas = ["Tus citas activas:\n"]
    for c in citas:
        serv = c.servicio.nombre if c.servicio else "Sin servicio"
        lineas.append(f"• #{c.pk} — {serv} — {fmt_dt_12(c.fecha_entrada)} — {c.estado}")
    lineas.append("\nPuedes cancelar diciendo: «Cancela mi cita #ID».")
    return "\n".join(lineas)


def _cliente_de(usuario):
    return Cliente.objects.filter(usuario_id=usuario.pk).first()


def _es_staff(usuario) -> bool:
    return usuario.rol in (Rol.ADMINISTRADOR, Rol.EMPLEADO)


def _lista_pacientes_corta(limite: int = 20) -> str:
    clientes = list(
        Cliente.objects.select_related("usuario")
        .filter(usuario__isnull=False)
        .order_by("usuario__name")[:limite]
    )
    if not clientes:
        return "No hay pacientes registrados todavía."
    bloques = []
    for c in clientes:
        nombre = c.usuario.name if c.usuario else f"Cliente {c.pk}"
        correo = c.usuario.email if c.usuario and c.usuario.email else "-"
        bloques.append(f"- ID: {c.pk}\nNombre: {nombre}\nCorreo: {correo}")
    return "\n\n".join(bloques)


def _buscar_cliente_por_texto(texto: str):
    """Resuelve paciente por #id cliente, id usuario, correo o nombre."""
    norm = intents._normalizar(texto or "")
    # Un número sin etiqueta corresponde al ID de Cliente que se muestra en
    # la lista. No probar después usuario_id: ambos IDs pueden colisionar.
    if re.fullmatch(r"\s*\d+\s*", texto or ""):
        return Cliente.objects.filter(pk=int(texto.strip())).select_related("usuario").first()
    m = re.search(r"\b(?:cliente|paciente)\s*#?\s*(\d+)\b", norm) or re.search(r"\b#(\d+)\b", norm)
    if m:
        cid = int(m.group(1))
        por_pk = Cliente.objects.filter(pk=cid).select_related("usuario").first()
        if por_pk:
            return por_pk
        por_usuario = Cliente.objects.filter(usuario_id=cid).select_related("usuario").first()
        if por_usuario:
            return por_usuario

    m_email = re.search(r"\b[\w.+-]+@[\w.-]+\.\w+\b", (texto or "").lower())
    if m_email:
        por_email = (
            Cliente.objects.select_related("usuario")
            .filter(usuario__email__iexact=m_email.group(0))
            .first()
        )
        if por_email:
            return por_email

    candidatos = Cliente.objects.select_related("usuario").filter(usuario__isnull=False)
    mejor, score = None, 0
    for c in candidatos:
        nombre = intents._normalizar(c.usuario.name or "")
        email = intents._normalizar(c.usuario.email or "")
        if not nombre and not email:
            continue
        if nombre and (nombre in norm or norm in nombre):
            sc = len(nombre) + 10
            if sc > score:
                mejor, score = c, sc
            continue
        if email and email in norm:
            if 20 > score:
                mejor, score = c, 20
            continue
        tokens = [t for t in nombre.split() if len(t) > 2]
        if tokens:
            hits = sum(1 for t in tokens if t in norm)
            if hits and hits >= max(1, (len(tokens) + 1) // 2):
                sc = hits * 5 + len(nombre)
                if sc > score:
                    mejor, score = c, sc
    return mejor


def _asignar_paciente(estado: dict, cli: Cliente) -> dict:
    estado["cliente_id"] = cli.pk
    estado["cliente_nombre"] = cli.usuario.name if cli.usuario else f"Cliente #{cli.pk}"
    return estado


_AVISO_CANCELAR = "Dale al botón de cancelar para salir del proceso y preguntar otra cosa."


def _prevalidar_horario(usuario, conv: Conversacion, estado: dict, fecha: datetime) -> str | None:
    """Detecta conflictos antes de pedir confirmación."""
    try:
        citas_svc.validar_reglas_agenda(
            fecha, citas_svc.calcular_fecha_salida(fecha), id_doctor=estado.get("doctor_id")
        )
    except BusinessError as e:
        estado["paso"] = "fecha"
        conv.estado = estado
        conv.save(update_fields=["estado", "actualizada_en"])
        rutas = _rutas_por_rol(usuario.rol)
        return (
            f"No pude registrar la cita: {e}\n\n"
            f"Puedes intentar con otra fecha/hora o revisar disponibilidad en {rutas['citas']}."
        )
    return None


def _resumen_agendar(estado: dict, fecha: datetime | None = None) -> str:
    lineas = ["Resumen de la cita:"]
    if estado.get("cliente_nombre"):
        lineas.append(f"• Paciente: {estado['cliente_nombre']} (#{estado.get('cliente_id')})")
    lineas.append(f"• Servicio: {estado.get('servicio_nombre') or '-'}")
    lineas.append(f"• Doctor: {estado.get('doctor_nombre') or '-'}")
    if fecha is not None:
        lineas.append(f"• Fecha: {fmt_dt_12(fecha)}")
    elif estado.get("fecha_iso"):
        try:
            lineas.append(f"• Fecha: {fmt_dt_12(datetime.fromisoformat(estado['fecha_iso']))}")
        except ValueError:
            lineas.append(f"• Fecha: {estado['fecha_iso']}")
    lineas.append("\n¿Confirmas el agendamiento? (sí / no)")
    return "\n".join(lineas)


def _agendar_para_usuario(usuario, servicio_id: int, fecha: datetime, doctor_id: int, cliente_id: int | None = None):
    if usuario.rol == Rol.CLIENTE:
        return citas_svc.agendar_como_cliente(fecha, servicio_id, usuario.pk, doctor_id)
    if not cliente_id:
        raise BusinessError(
            "Como administrador/empleado necesito el paciente. "
            "Indica el nombre, correo o «cliente #ID»."
        )
    return citas_svc.agendar(fecha, servicio_id, cliente_id, id_doctor=doctor_id)


def _pedir_doctor(estado: dict, conv: Conversacion) -> str:
    doctores = list(
        Doctor.objects.filter(activo=True, servicios__pk=estado.get("servicio_id"))
        .distinct().order_by("apellido", "nombre")
    )
    if not doctores:
        conv.estado = {}
        conv.save(update_fields=["estado", "actualizada_en"])
        return "No hay doctores activos registrados para ese servicio. Contacta a la clínica para que puedan ayudarte."
    estado["paso"] = "doctor"
    conv.estado = estado
    conv.save(update_fields=["estado", "actualizada_en"])
    lista = "\n".join(f"{i}. {doctor.nombre_completo}" for i, doctor in enumerate(doctores, 1))
    return f"¿Qué doctor prefieres para **{estado.get('servicio_nombre', 'este servicio')}**? Elige un número o escribe su nombre:\n{lista}"


def _pedir_paciente(estado: dict, conv: Conversacion, extra: str = "") -> str:
    estado["flujo"] = "agendar"
    estado["paso"] = "paciente"
    conv.estado = estado
    conv.save(update_fields=["estado", "actualizada_en"])
    msg = (
        "Para agendar como administrador/empleado necesito el **paciente**.\n"
        "Indica su nombre, correo o «cliente #ID».\n\n"
        f"Pacientes recientes:\n{_lista_pacientes_corta()}\n\n{_AVISO_CANCELAR}"
    )
    if extra:
        return f"{extra}\n\n{msg}"
    return msg


def _avanzar_tras_servicio(usuario, estado: dict, conv: Conversacion, servicio, texto: str) -> str:
    estado["servicio_id"] = servicio.pk
    estado["servicio_nombre"] = servicio.nombre
    fecha = intents.extraer_fecha(texto)
    if fecha and fecha.hour == 0 and fecha.minute == 0 and not intents.extraer_hora(texto):
        estado["fecha_parcial"] = fecha.date().isoformat()
    if fecha and (intents.extraer_hora(texto) or fecha.hour or fecha.minute):
        estado["fecha_iso"] = fecha.isoformat(timespec="minutes")
    return _pedir_doctor(estado, conv)


def _flujo_agendar(usuario, conv: Conversacion, texto: str) -> str:
    estado = dict(conv.estado or {})
    estado["flujo"] = "agendar"
    paso = estado.get("paso", "servicio")
    servicios = list(Servicio.objects.order_by("nombre"))
    norm = intents._normalizar(texto)
    staff = _es_staff(usuario)

    if re.search(r"\b(cancelar|olvidalo|no quiero|salir|abortar)\b", norm) and paso != "confirmar":
        conv.estado = {}
        conv.save(update_fields=["estado", "actualizada_en"])
        return "De acuerdo, cancelé el agendamiento. ¿En qué más te ayudo?"

    # Staff: capturar paciente si lo mencionan en cualquier paso
    if staff and not estado.get("cliente_id"):
        cli = _buscar_cliente_por_texto(texto)
        if cli:
            _asignar_paciente(estado, cli)

    if paso == "paciente":
        if not estado.get("cliente_id"):
            cli = _buscar_cliente_por_texto(texto)
            if not cli:
                conv.estado = estado
                conv.save(update_fields=["estado", "actualizada_en"])
                return (
                    "No encontré ese paciente. Prueba con el nombre completo, el correo "
                    "o «cliente #ID».\n\n"
                    f"Pacientes disponibles:\n{_lista_pacientes_corta()}\n\n{_AVISO_CANCELAR}"
                )
            _asignar_paciente(estado, cli)
        # Continuar según lo que ya tengamos capturado
        if estado.get("servicio_id") and not estado.get("doctor_id"):
            return _pedir_doctor(estado, conv)
        if estado.get("servicio_id") and estado.get("fecha_iso"):
            error = _prevalidar_horario(usuario, conv, estado, datetime.fromisoformat(estado["fecha_iso"]))
            if error:
                return error
            estado["paso"] = "confirmar"
            conv.estado = estado
            conv.save(update_fields=["estado", "actualizada_en"])
            return (
                f"Paciente **{estado['cliente_nombre']}** anotado.\n\n"
                + _resumen_agendar(estado)
            )
        if estado.get("servicio_id"):
            estado["paso"] = "fecha"
            conv.estado = estado
            conv.save(update_fields=["estado", "actualizada_en"])
            return (
                f"Paciente **{estado['cliente_nombre']}**. "
                "Indica fecha y hora (ej. «mañana a las 10 AM»)."
            )
        estado["paso"] = "servicio"
        conv.estado = estado
        conv.save(update_fields=["estado", "actualizada_en"])
        if not servicios:
            conv.estado = {}
            conv.save(update_fields=["estado", "actualizada_en"])
            return "No hay servicios registrados en el sistema todavía."
        lista = "\n".join(f"{i}. {s.nombre} ({_fmt_precio(s.costo)})" for i, s in enumerate(servicios, 1))
        return (
            f"Paciente **{estado['cliente_nombre']}** seleccionado.\n"
            f"¿Qué servicio deseas agendar?\n{lista}"
        )

    if paso == "servicio":
        if staff and not estado.get("cliente_id"):
            return _pedir_paciente(estado, conv)
        servicio = intents.coincidir_servicio(texto, servicios)
        if not servicio and estado.get("servicio_id"):
            servicio = next((s for s in servicios if s.pk == estado["servicio_id"]), None)
        if not servicio:
            if not servicios:
                conv.estado = {}
                conv.save(update_fields=["estado", "actualizada_en"])
                return "No hay servicios registrados en el sistema todavía."
            lista = "\n".join(f"{i}. {s.nombre} ({_fmt_precio(s.costo)})" for i, s in enumerate(servicios, 1))
            estado["paso"] = "servicio"
            conv.estado = estado
            conv.save(update_fields=["estado", "actualizada_en"])
            return f"¿Qué servicio deseas agendar? Elige un número o nómbralo:\n{lista}"
        return _avanzar_tras_servicio(usuario, estado, conv, servicio, texto)

    if paso == "doctor":
        doctores = list(Doctor.objects.filter(
            activo=True, servicios__pk=estado.get("servicio_id")
        ).distinct().order_by("apellido", "nombre"))
        norm_texto = intents._normalizar(texto)
        doctor = None
        if norm_texto.isdigit():
            indice = int(norm_texto) - 1
            if 0 <= indice < len(doctores):
                doctor = doctores[indice]
        if not doctor:
            doctor = next((d for d in doctores if intents._normalizar(d.nombre_completo) == norm_texto), None)
        if not doctor:
            return _pedir_doctor(estado, conv)
        estado["doctor_id"] = doctor.pk
        estado["doctor_nombre"] = doctor.nombre_completo
        if estado.get("fecha_iso"):
            fecha = datetime.fromisoformat(estado["fecha_iso"])
            error = _prevalidar_horario(usuario, conv, estado, fecha)
            if error:
                return error
            estado["paso"] = "confirmar"
            conv.estado = estado
            conv.save(update_fields=["estado", "actualizada_en"])
            return _resumen_agendar(estado, fecha)
        estado["paso"] = "fecha"
        conv.estado = estado
        conv.save(update_fields=["estado", "actualizada_en"])
        if estado.get("fecha_parcial"):
            fecha_parcial = datetime.fromisoformat(estado["fecha_parcial"])
            return f"Doctor **{doctor.nombre_completo}** seleccionado. ¿A qué hora el {fecha_parcial.strftime('%d/%m/%Y')}?"
        return f"Doctor **{doctor.nombre_completo}** seleccionado. Indica fecha y hora (ej. «mañana a las 10 AM»)."

    if paso == "fecha":
        if staff and not estado.get("cliente_id"):
            return _pedir_paciente(estado, conv)
        fecha = intents.extraer_fecha(texto)
        parcial = estado.get("fecha_parcial")
        if parcial and not fecha:
            hora = intents.extraer_hora(texto)
            if hora:
                d = datetime.fromisoformat(parcial)
                fecha = d.replace(hour=hora[0], minute=hora[1])
        elif parcial and fecha and not intents.extraer_hora(texto) and fecha.hour == 0:
            hora = intents.extraer_hora(texto)
            if hora:
                fecha = fecha.replace(hour=hora[0], minute=hora[1])
            else:
                return "Necesito la hora. Ejemplo: 10 AM o 3 PM."
        if not fecha:
            return "No entendí la fecha/hora. Prueba con «mañana a las 10 AM» o «25/11/2026 9 AM»."
        if not intents.extraer_hora(texto) and fecha.hour == 0 and fecha.minute == 0 and not parcial:
            estado["fecha_parcial"] = fecha.date().isoformat()
            conv.estado = estado
            conv.save(update_fields=["estado", "actualizada_en"])
            return f"¿A qué hora el {fecha.strftime('%d/%m/%Y')}?"
        if intents.extraer_hora(texto) and parcial and (not fecha or fecha.date().isoformat() != parcial):
            d = datetime.fromisoformat(parcial)
            h = intents.extraer_hora(texto)
            fecha = d.replace(hour=h[0], minute=h[1])
        estado["fecha_iso"] = fecha.isoformat(timespec="minutes")
        error = _prevalidar_horario(usuario, conv, estado, fecha)
        if error:
            return error
        estado["paso"] = "confirmar"
        estado.pop("fecha_parcial", None)
        conv.estado = estado
        conv.save(update_fields=["estado", "actualizada_en"])
        return _resumen_agendar(estado, fecha)

    if paso == "confirmar":
        if staff and not estado.get("cliente_id"):
            # Si en la confirmación aún no hay paciente, pedirlo sin perder el resto
            return _pedir_paciente(estado, conv, "Antes de confirmar falta el paciente.")
        if re.search(r"\b(si|sí|ok|okay|confirmo|dale|acepto|claro)\b", norm):
            try:
                fecha = datetime.fromisoformat(estado["fecha_iso"])
                cita = _agendar_para_usuario(
                    usuario,
                    int(estado["servicio_id"]),
                    fecha,
                    int(estado["doctor_id"]),
                    estado.get("cliente_id"),
                )
            except BusinessError as e:
                # Si falta paciente, no borrar el progreso: pedirlo
                if staff and not estado.get("cliente_id"):
                    return _pedir_paciente(estado, conv, str(e))
                conv.estado = {}
                conv.save(update_fields=["estado", "actualizada_en"])
                rutas = _rutas_por_rol(usuario.rol)
                return (
                    f"No pude registrar la cita: {e}\n\n"
                    f"Puedes intentar con otra fecha/hora o revisar disponibilidad en {rutas['citas']}."
                )
            except Exception:
                logger.exception("Error agendando desde Claudio")
                conv.estado = {}
                conv.save(update_fields=["estado", "actualizada_en"])
                return "Ocurrió un error al registrar la cita. Inténtalo de nuevo en unos momentos."
            paciente_txt = ""
            if cita.cliente_id and getattr(cita.cliente, "usuario", None):
                paciente_txt = f"• Paciente: {cita.cliente.usuario.name}\n"
            elif estado.get("cliente_nombre"):
                paciente_txt = f"• Paciente: {estado['cliente_nombre']}\n"
            conv.estado = {}
            conv.save(update_fields=["estado", "actualizada_en"])
            return (
                f"¡Listo! Cita **#{cita.pk}** agendada.\n"
                f"{paciente_txt}"
                f"• Servicio: {cita.servicio.nombre if cita.servicio else '-'}\n"
                f"• Doctor: {cita.doctor.nombre_completo if cita.doctor else '-'}\n"
                f"• Fecha: {fmt_dt_12(cita.fecha_entrada)}\n"
                f"• Estado: {cita.estado}\n\n"
                "¿Necesitas algo más?"
            )
        if re.search(r"\b(no|nop|cancel|mejor no)\b", norm):
            conv.estado = {}
            conv.save(update_fields=["estado", "actualizada_en"])
            return "Agendamiento cancelado. ¿Quieres intentar con otra fecha o servicio?"
        # Si escribe un paciente en este paso, capturarlo y re-mostrar resumen
        if staff:
            cli = _buscar_cliente_por_texto(texto)
            if cli:
                _asignar_paciente(estado, cli)
                conv.estado = estado
                conv.save(update_fields=["estado", "actualizada_en"])
                return _resumen_agendar(estado)
        return "Responde **sí** para confirmar o **no** para cancelar."

    conv.estado = {}
    conv.save(update_fields=["estado", "actualizada_en"])
    return "Reinicié el flujo de agendamiento. Di «quiero agendar una cita» para empezar."


def _abortar_accion(conv: Conversacion, habia_flujo: bool) -> str:
    conv.estado = {}
    conv.save(update_fields=["estado", "actualizada_en"])
    if habia_flujo:
        return "Listo, cancelé la acción en curso. No modifiqué ninguna cita. ¿En qué más te ayudo?"
    return "No hay ninguna acción en curso. Si quieres anular una cita, pulsa **Cancelar cita**."


def _datos_persona(cita) -> tuple[str, str]:
    usuario = cita.cliente.usuario if cita.cliente and cita.cliente.usuario_id else None
    nombre = usuario.name if usuario and usuario.name else "-"
    correo = usuario.email if usuario and usuario.email else "-"
    return nombre, correo


def _fmt_cita_bloque(cita) -> str:
    nombre, correo = _datos_persona(cita)
    servicio = cita.servicio.nombre if cita.servicio else "-"
    return (
        f"- ID: {cita.pk}\n"
        f"Nombre: {nombre}\n"
        f"Correo: {correo}\n"
        f"Servicio: {servicio}\n"
        f"Fecha: {fmt_dt_12(cita.fecha_entrada)}\n"
        f"Estado: {cita.estado}"
    )


def _citas_visibles(usuario, limite: int = 15):
    if _es_staff(usuario):
        return list(citas_svc.buscar_activas()[:limite])
    return list(citas_svc.buscar_activas(usuario_id=usuario.pk)[:limite])


def _puede_gestionar_cita(usuario, cita) -> bool:
    if _es_staff(usuario):
        return True
    return bool(cita.cliente_id and cita.cliente.usuario_id == usuario.pk)


def _obtener_cita(cita_id: int):
    try:
        return citas_svc.obtener(cita_id)
    except Http404:
        return None


def _id_en_texto(texto: str, solo_si_es_el_mensaje: bool = False) -> int | None:
    bruto = (texto or "").strip()
    if solo_si_es_el_mensaje:
        m = re.fullmatch(r"#?\s*(\d+)\s*", bruto)
        return int(m.group(1)) if m else None
    m = re.search(r"(?:cita\s*)?#\s*(\d+)", bruto, flags=re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"\bcita\s+(\d+)\b", intents._normalizar(bruto))
    if m:
        return int(m.group(1))
    return None


def _pedir_eleccion_cita(usuario, conv: Conversacion, flujo: str, titulo: str) -> str:
    citas = _citas_visibles(usuario)
    if not citas:
        conv.estado = {}
        conv.save(update_fields=["estado", "actualizada_en"])
        if _es_staff(usuario):
            return "No hay citas activas para gestionar."
        return "No tienes citas activas."
    conv.estado = {"flujo": flujo, "paso": "elegir"}
    conv.save(update_fields=["estado", "actualizada_en"])
    bloques = "\n\n".join(_fmt_cita_bloque(c) for c in citas)
    alcance = "cualquier paciente" if _es_staff(usuario) else "tus citas"
    return f"{titulo}\nEstas son las citas activas ({alcance}):\n\n{bloques}\n\nEscribe el ID de la cita.\n\n{_AVISO_CANCELAR}"


def _resolver_cita_elegida(usuario, texto: str):
    cita_id = _id_en_texto(texto, solo_si_es_el_mensaje=True) or _id_en_texto(texto)
    if not cita_id:
        return None, None
    cita = _obtener_cita(cita_id)
    if not cita:
        return cita_id, None
    if not _puede_gestionar_cita(usuario, cita):
        return cita_id, "ajena"
    return cita_id, cita


def _flujo_cancelar(usuario, conv: Conversacion, texto: str) -> str:
    estado = dict(conv.estado or {})
    if estado.get("paso") != "elegir":
        directo = _id_en_texto(texto)
        if not directo:
            return _pedir_eleccion_cita(usuario, conv, "cancelar", "¿Cuál cita deseas cancelar?")
        estado = {"flujo": "cancelar", "paso": "elegir"}

    cita_id, cita = _resolver_cita_elegida(usuario, texto)
    if cita == "ajena":
        return "Esa cita no es tuya. Solo puedes cancelar tus propias citas."
    if not cita:
        if cita_id:
            return "No encontré una cita con ese ID. Revisa el número e inténtalo de nuevo."
        return _pedir_eleccion_cita(usuario, conv, "cancelar", "¿Cuál cita deseas cancelar?")
    if cita.estado not in (EstadoCita.PENDIENTE, EstadoCita.CONFIRMADA):
        conv.estado = {}
        conv.save(update_fields=["estado", "actualizada_en"])
        return "Esa cita ya no está activa, así que no se puede cancelar."

    try:
        if _es_staff(usuario):
            citas_svc.cancelar_como_staff(cita.pk)
        else:
            citas_svc.cancelar_como_cliente(cita.pk, usuario.pk)
    except BusinessError as e:
        conv.estado = {}
        conv.save(update_fields=["estado", "actualizada_en"])
        return f"No pude cancelar la cita: {e}"
    except Exception:
        logger.exception("Error cancelando desde Claudio")
        conv.estado = {}
        conv.save(update_fields=["estado", "actualizada_en"])
        return "Hubo un error al cancelar. Inténtalo de nuevo."
    conv.estado = {}
    conv.save(update_fields=["estado", "actualizada_en"])
    nombre, _correo = _datos_persona(cita)
    return (
        f"La cita **#{cita.pk}** de {nombre} fue cancelada.\n"
        f"Servicio: {cita.servicio.nombre if cita.servicio else '-'}\n"
        f"Fecha: {fmt_dt_12(cita.fecha_entrada)}"
    )


def _resumen_actualizar(estado: dict) -> str:
    return (
        "Resumen del cambio:\n"
        f"- ID: {estado.get('cita_id')}\n"
        f"Nombre: {estado.get('paciente_nombre') or '-'}\n"
        f"Correo: {estado.get('paciente_correo') or '-'}\n"
        f"Servicio: {estado.get('servicio_nombre') or '-'}\n"
        f"Fecha: {estado.get('fecha_texto') or '-'}\n\n"
        "¿Confirmas la actualización? (sí / no)"
    )


def _flujo_actualizar(usuario, conv: Conversacion, texto: str) -> str:
    estado = dict(conv.estado or {})
    estado["flujo"] = "actualizar"
    paso = estado.get("paso") or "elegir"
    norm = intents._normalizar(texto)
    servicios = list(Servicio.objects.order_by("nombre"))

    if paso == "elegir":
        cita_id, cita = _resolver_cita_elegida(usuario, texto)
        if cita == "ajena":
            return "Esa cita no es tuya. Solo puedes actualizar tus propias citas."
        if cita is None:
            if cita_id:
                return "No encontré una cita activa con ese ID."
            return _pedir_eleccion_cita(
                usuario, conv, "actualizar", "¿Cuál cita deseas actualizar?"
            )
        if cita.estado not in (EstadoCita.PENDIENTE, EstadoCita.CONFIRMADA):
            return "Esa cita ya no está activa. Elige una cita pendiente o confirmada."
        nombre, correo = _datos_persona(cita)
        estado.update({
            "paso": "cambios",
            "cita_id": cita.pk,
            "paciente_nombre": nombre,
            "paciente_correo": correo,
            "cliente_id": cita.cliente_id,
            "servicio_id": cita.servicio_id,
            "servicio_nombre": cita.servicio.nombre if cita.servicio else "-",
            "doctor_id": cita.doctor_id,
            "doctor_nombre": cita.doctor.nombre_completo if cita.doctor else "-",
            "fecha_iso": cita.fecha_entrada.isoformat(timespec="minutes") if cita.fecha_entrada else "",
            "fecha_texto": fmt_dt_12(cita.fecha_entrada),
            "estado_cita": cita.estado,
        })
        conv.estado = estado
        conv.save(update_fields=["estado", "actualizada_en"])
        return (
            "Cita seleccionada:\n"
            f"{_fmt_cita_bloque(cita)}\n\n"
            "Indica el nuevo servicio, la nueva fecha y hora, o ambos.\n"
            "Ejemplo: «limpieza mañana a las 11» o solo «mañana a las 4 pm»."
        )

    if paso == "cambios":
        servicio = intents.coincidir_servicio(texto, servicios)
        fecha = intents.extraer_fecha(texto)
        parcial = estado.get("fecha_parcial")
        if parcial and intents.extraer_hora(texto) and not (fecha and intents.extraer_hora(texto)):
            hora = intents.extraer_hora(texto)
            fecha = datetime.fromisoformat(parcial).replace(hour=hora[0], minute=hora[1])
        cambio = False
        if servicio and servicio.pk != estado.get("servicio_id"):
            estado["servicio_id"] = servicio.pk
            estado["servicio_nombre"] = servicio.nombre
            cambio = True
        if fecha and (intents.extraer_hora(texto) or fecha.hour or fecha.minute):
            estado["fecha_iso"] = fecha.isoformat(timespec="minutes")
            estado["fecha_texto"] = fmt_dt_12(fecha)
            estado.pop("fecha_parcial", None)
            cambio = True
        elif fecha:
            estado["fecha_parcial"] = fecha.date().isoformat()
            conv.estado = estado
            conv.save(update_fields=["estado", "actualizada_en"])
            return f"¿A qué hora el {fecha.strftime('%d/%m/%Y')}? El servicio se conserva si no indicas otro."
        if not cambio:
            return (
                "No identifiqué un cambio. Dime un servicio, una fecha con hora, o ambos.\n"
                "Ejemplo: «mañana a las 10 AM»."
            )
        estado["paso"] = "confirmar"
        conv.estado = estado
        conv.save(update_fields=["estado", "actualizada_en"])
        return _resumen_actualizar(estado)

    if paso == "confirmar":
        if re.search(r"\b(no|nop|cancel|mejor no)\b", norm):
            conv.estado = {}
            conv.save(update_fields=["estado", "actualizada_en"])
            return "Actualización cancelada. La cita queda como estaba."
        if not re.search(r"\b(si|sí|ok|okay|confirmo|dale|acepto|claro)\b", norm):
            return "Responde **sí** para guardar el cambio o **no** para dejar la cita como está."
        try:
            fecha = datetime.fromisoformat(estado["fecha_iso"])
            if _es_staff(usuario):
                cita = citas_svc.actualizar(
                    int(estado["cita_id"]),
                    fecha,
                    int(estado["servicio_id"]) if estado.get("servicio_id") else None,
                    int(estado["cliente_id"]) if estado.get("cliente_id") else None,
                    estado.get("estado_cita") or EstadoCita.PENDIENTE,
                    int(estado["doctor_id"]),
                )
            else:
                cita = citas_svc.actualizar_como_cliente(
                    int(estado["cita_id"]),
                    fecha,
                    int(estado["servicio_id"]) if estado.get("servicio_id") else None,
                    usuario.pk,
                    int(estado["doctor_id"]),
                )
        except BusinessError as e:
            conv.estado = {}
            conv.save(update_fields=["estado", "actualizada_en"])
            return f"No pude actualizar la cita: {e}"
        except Exception:
            logger.exception("Error actualizando desde Claudio")
            conv.estado = {}
            conv.save(update_fields=["estado", "actualizada_en"])
            return "Ocurrió un error al actualizar la cita. Inténtalo de nuevo."
        conv.estado = {}
        conv.save(update_fields=["estado", "actualizada_en"])
        nota = ""
        if not _es_staff(usuario):
            nota = "\nQuedó en estado **PENDIENTE** para revisión."
        return (
            f"Cita **#{cita.pk}** actualizada.\n"
            f"- ID: {cita.pk}\n"
            f"Nombre: {estado.get('paciente_nombre') or '-'}\n"
            f"Correo: {estado.get('paciente_correo') or '-'}\n"
            f"Servicio: {cita.servicio.nombre if cita.servicio else '-'}\n"
            f"Doctor: {cita.doctor.nombre_completo if cita.doctor else '-'}\n"
            f"Fecha: {fmt_dt_12(cita.fecha_entrada)}\n"
            f"Estado: {cita.estado}"
            f"{nota}"
        )

    conv.estado = {}
    conv.save(update_fields=["estado", "actualizada_en"])
    return "Reinicié la actualización. Di «actualizar cita» para empezar de nuevo."


def _respuesta_desconocida(usuario) -> str:
    return (
        "No estoy seguro de haber entendido. Puedo ayudarte con:\n"
        "• Servicios y precios\n"
        "• Doctores y los servicios que atienden\n"
        "• Agendar / ver / cancelar citas\n"
        "• Guía de navegación\n"
        "• Contacto y horario\n\n"
        "Escribe tu consulta con otras palabras o di «ayuda»."
    )


def _intentar_agendar_directo(usuario, conv: Conversacion, texto: str) -> str | None:
    """Si el usuario da servicio+fecha en un solo mensaje, avanza el flujo."""
    servicios = list(Servicio.objects.order_by("nombre"))
    servicio = intents.coincidir_servicio(texto, servicios)
    fecha = intents.extraer_fecha(texto)
    staff = _es_staff(usuario)
    estado: dict = {"flujo": "agendar"}

    if staff:
        cli = _buscar_cliente_por_texto(texto)
        if cli:
            _asignar_paciente(estado, cli)

    if servicio and fecha and intents.extraer_hora(texto):
        estado.update({
            "servicio_id": servicio.pk,
            "servicio_nombre": servicio.nombre,
            "fecha_iso": fecha.isoformat(timespec="minutes"),
        })
        if staff and not estado.get("cliente_id"):
            return _pedir_paciente(estado, conv, "Anoté servicio y fecha.")
        return _pedir_doctor(estado, conv)

    if servicio or fecha or (staff and estado.get("cliente_id")):
        if staff and not estado.get("cliente_id"):
            if servicio:
                estado["servicio_id"] = servicio.pk
                estado["servicio_nombre"] = servicio.nombre
            if fecha:
                if intents.extraer_hora(texto):
                    estado["fecha_iso"] = fecha.isoformat(timespec="minutes")
                else:
                    estado["fecha_parcial"] = fecha.date().isoformat()
            return _pedir_paciente(estado, conv)

        if servicio:
            estado["servicio_id"] = servicio.pk
            estado["servicio_nombre"] = servicio.nombre
            estado["paso"] = "doctor"
        else:
            estado["paso"] = "servicio"
        if fecha:
            if intents.extraer_hora(texto):
                estado["fecha_iso"] = fecha.isoformat(timespec="minutes")
            else:
                estado["fecha_parcial"] = fecha.date().isoformat()
        conv.estado = estado
        conv.save(update_fields=["estado", "actualizada_en"])
        if servicio and not fecha:
            return _pedir_doctor(estado, conv)
        if fecha and not servicio:
            estado["paso"] = "servicio"
            conv.estado = estado
            conv.save(update_fields=["estado", "actualizada_en"])
            lista = "\n".join(f"{i}. {s.nombre}" for i, s in enumerate(servicios, 1))
            return f"Fecha anotada. ¿Qué servicio deseas?\n{lista}"
        if servicio and fecha and not intents.extraer_hora(texto):
            return _pedir_doctor(estado, conv)
    return None


def procesar_local(usuario, conv: Conversacion, texto: str) -> str:
    estado = conv.estado or {}
    intencion = intents.detectar_intencion(texto, estado)

    if intencion == "cancelar_accion":
        return _abortar_accion(conv, bool(estado.get("flujo")))
    if intencion == "continuar_agendar":
        return _flujo_agendar(usuario, conv, texto)
    if intencion == "continuar_cancelar":
        return _flujo_cancelar(usuario, conv, texto)
    if intencion == "continuar_actualizar":
        return _flujo_actualizar(usuario, conv, texto)

    if intencion == "saludo":
        return f"¡Hola {usuario.name}! ¿En qué puedo ayudarte?"
    if intencion == "despedida":
        return "¡Con gusto! Si necesitas algo más, aquí estaré. Que tengas un excelente día."
    if intencion == "servicios":
        return herramienta_servicios()
    if intencion == "doctores":
        return herramienta_doctores()
    if intencion == "navegacion":
        return herramienta_navegacion(usuario, texto)
    if intencion == "contacto":
        return herramienta_contacto()
    if intencion == "perfil":
        return herramienta_navegacion(usuario, "perfil")
    if intencion == "mis_citas":
        return herramienta_mis_citas(usuario)
    if intencion == "cancelar":
        conv.estado = {}
        conv.save(update_fields=["estado", "actualizada_en"])
        return _flujo_cancelar(usuario, conv, texto)
    if intencion == "actualizar":
        conv.estado = {}
        conv.save(update_fields=["estado", "actualizada_en"])
        return _flujo_actualizar(usuario, conv, texto)
    if intencion == "agendar":
        directo = _intentar_agendar_directo(usuario, conv, texto)
        if directo:
            return directo
        conv.estado = {"flujo": "agendar", "paso": "servicio"}
        conv.save(update_fields=["estado", "actualizada_en"])
        return _flujo_agendar(usuario, conv, texto)

    # Heurística: si menciona un servicio conocido, ofrecer info
    servicios = list(Servicio.objects.order_by("nombre"))
    s = intents.coincidir_servicio(texto, servicios)
    if s:
        desc = (s.descripcion or "Sin descripción").strip()
        return (
            f"**{s.nombre}**\n{desc}\nPrecio: {_fmt_precio(s.costo)}\n\n"
            "¿Quieres agendar este servicio?"
        )
    return _respuesta_desconocida(usuario)


def _llm_disponible() -> bool:
    return bool(getattr(settings, "CLAUDIO_API_KEY", "") or "")


def _llamar_llm(usuario, conv: Conversacion, texto: str, historial_msgs: list) -> str | None:
    """LLM opcional con function-calling ligero vía prompt JSON. Falla → None (usa NLU local)."""
    if not _llm_disponible():
        return None
    api_key = settings.CLAUDIO_API_KEY
    base = getattr(settings, "CLAUDIO_API_BASE", "https://api.openai.com/v1")
    modelo = getattr(settings, "CLAUDIO_MODEL", "gpt-4o-mini")

    rutas = _rutas_por_rol(usuario.rol)
    servicios = list(Servicio.objects.order_by("nombre")[:40])
    catalogo = [{"id": s.pk, "nombre": s.nombre, "costo": float(s.costo)} for s in servicios]

    system = (
        "Eres Claudio, asistente virtual de la clínica odontológica Dr. Wilson Montenegro. "
        f"El usuario se llama {usuario.name} y su rol es {usuario.rol}. "
        f"Rutas útiles: {json.dumps(rutas, ensure_ascii=False)}. "
        f"Servicios: {json.dumps(catalogo, ensure_ascii=False)}. "
        f"Contacto: {json.dumps(settings.CONTACTO, ensure_ascii=False)}. "
        f"Horario: lunes-viernes {settings.HORARIO_APERTURA}-{settings.HORARIO_CIERRE}, "
        f"sábados {settings.HORARIO_APERTURA_SABADO}-{settings.HORARIO_CIERRE_SABADO}, domingos cerrado. "
        "Responde en español, breve y claro. "
        "Si el usuario quiere agendar, responde SOLO un JSON: "
        '{"accion":"agendar","servicio_id":N,"fecha_iso":"YYYY-MM-DDTHH:MM"} '
        "cuando tengas ambos datos; si faltan, pregunta. "
        "Si quiere listar servicios: {\"accion\":\"servicios\"}. "
        "Si quiere ver citas: {\"accion\":\"mis_citas\"}. "
        "Si quiere cancelar: {\"accion\":\"cancelar\",\"cita_id\":N}. "
        "Si es ayuda de navegación: {\"accion\":\"navegacion\",\"tema\":\"...\"}. "
        "Si es contacto: {\"accion\":\"contacto\"}. "
        "Para charla normal responde texto plano (sin JSON)."
    )
    messages = [{"role": "system", "content": system}]
    for m in historial_msgs[-12:]:
        role = "assistant" if m.rol == Mensaje.Rol.ASISTENTE else "user"
        messages.append({"role": role, "content": m.contenido})
    messages.append({"role": "user", "content": texto})

    try:
        r = requests.post(
            f"{base.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"model": modelo, "messages": messages, "temperature": 0.3},
            timeout=25,
        )
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"].strip()
    except Exception:
        logger.exception("Claudio LLM no disponible; se usa NLU local")
        return None

    # ¿JSON de acción?
    try:
        raw = content
        if "```" in raw:
            raw = re.sub(r"```(?:json)?|```", "", raw).strip()
        if raw.startswith("{") and raw.endswith("}"):
            data = json.loads(raw)
            accion = data.get("accion")
            if accion == "servicios":
                return herramienta_servicios()
            if accion == "doctores":
                return herramienta_doctores()
            if accion == "mis_citas":
                return herramienta_mis_citas(usuario)
            if accion == "contacto":
                return herramienta_contacto()
            if accion == "navegacion":
                return herramienta_navegacion(usuario, data.get("tema", ""))
            if accion == "cancelar":
                conv.estado = {"flujo": "cancelar", "paso": "elegir", "cita_id": data.get("cita_id")}
                conv.save(update_fields=["estado", "actualizada_en"])
                return _flujo_cancelar(usuario, conv, f"#{data.get('cita_id')}" if data.get("cita_id") else texto)
            if accion == "agendar":
                sid = data.get("servicio_id")
                fecha_iso = data.get("fecha_iso")
                estado = {
                    "flujo": "agendar",
                    "servicio_id": int(sid) if sid else None,
                    "servicio_nombre": next((s.nombre for s in servicios if sid and s.pk == int(sid)), str(sid or "")),
                    "fecha_iso": fecha_iso,
                }
                estado = {k: v for k, v in estado.items() if v is not None and v != ""}
                if _es_staff(usuario):
                    cli = _buscar_cliente_por_texto(texto)
                    cid = data.get("cliente_id")
                    if cli:
                        _asignar_paciente(estado, cli)
                    elif cid:
                        cli2 = Cliente.objects.filter(pk=int(cid)).select_related("usuario").first()
                        if cli2:
                            _asignar_paciente(estado, cli2)
                    if not estado.get("cliente_id"):
                        return _pedir_paciente(estado, conv, "Anoté los datos de la cita.")
                if sid:
                    if fecha_iso:
                        estado["fecha_iso"] = fecha_iso
                    return _pedir_doctor(estado, conv)
                return content if not isinstance(data, dict) else "¿Me indicas servicio, fecha y hora para agendar?"
    except (json.JSONDecodeError, TypeError, ValueError, KeyError):
        pass
    return content


def procesar_mensaje(usuario, texto: str) -> dict:
    texto = (texto or "").strip()
    if not texto:
        return {"error": "Escribe un mensaje para continuar."}
    if len(texto) > 2000:
        return {"error": "El mensaje es demasiado largo (máx. 2000 caracteres)."}

    conv = obtener_o_crear_conversacion(usuario)
    _guardar(conv, Mensaje.Rol.USUARIO, texto)

    intencion = intents.detectar_intencion(texto, conv.estado or {})
    estructurada = intencion in {
        "agendar", "cancelar", "actualizar", "navegacion", "cancelar_accion",
        "continuar_agendar", "continuar_cancelar", "continuar_actualizar",
        "mis_citas", "servicios", "doctores", "contacto",
    }
    # Flujos de citas y la guía se resuelven en local para no listar pacientes
    # ni rutas cuando la persona solo pregunta cómo hacer algo.
    if (conv.estado or {}).get("flujo") or estructurada or not _llm_disponible():
        respuesta = procesar_local(usuario, conv, texto)
    else:
        msgs = list(conv.mensajes.order_by("creado_en"))
        respuesta = _llamar_llm(usuario, conv, texto, msgs[:-1])
        if not respuesta:
            respuesta = procesar_local(usuario, conv, texto)

    asistente = _guardar(conv, Mensaje.Rol.ASISTENTE, respuesta)
    conv.actualizada_en = timezone.now()
    conv.save(update_fields=["actualizada_en"])
    return {"mensaje": serializar_mensaje(asistente), "estado": conv.estado or {}}
