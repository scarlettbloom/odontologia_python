"""Motor de Claudio: NLU local + herramientas del sistema (+ LLM opcional)."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime

import requests
from django.conf import settings
from django.utils import timezone

from accounts.models import Cliente, Rol
from citas import services as citas_svc
from citas.models import EstadoCita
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
    lineas.append("\nSi quieres agendar, dime por ejemplo: «Agéndame una limpieza mañana a las 10».")
    return "\n".join(lineas)


def herramienta_navegacion(usuario, tema: str = "") -> str:
    rutas = _rutas_por_rol(usuario.rol)
    tema_n = intents._normalizar(tema)
    if "cita" in tema_n or "agendar" in tema_n or "reserv" in tema_n:
        if usuario.rol == Rol.CLIENTE:
            return (
                "Para agendar una cita paso a paso:\n"
                f"1. Entra a **Mis Citas**: {rutas['citas']}\n"
                "2. Pulsa el botón **Agendar cita**\n"
                "3. Elige el servicio y la fecha/hora (horario 6:00 AM – 8:00 PM; dura 1 hora)\n"
                "4. Confirma\n\n"
                "También puedo agendarla yo por este chat: dime el servicio, la fecha y la hora."
            )
        return (
            "Para agendar una cita (panel interno):\n"
            f"1. Ve a **Citas**: {rutas['citas']}\n"
            "2. Completa paciente, servicio, fecha/hora y estado\n"
            "3. Guarda\n\n"
            "También puedo agendarla yo por este chat: indícame el **paciente** "
            "(nombre, correo o «cliente #ID»), el servicio, la fecha y la hora.\n"
            "Recuerda: no se permiten solapamientos ni horarios fuera de 6:00 AM – 8:00 PM."
        )
    if "cancel" in tema_n:
        return (
            "Para cancelar una cita:\n"
            f"1. Abre {rutas['citas']}\n"
            "2. En la fila de la cita, usa el botón de cancelar/anular\n"
            "3. Las citas **confirmadas** solo se pueden cancelar hasta 2 horas antes\n\n"
            "También puedes pedirme: «Cancela mi cita»."
        )
    if "servic" in tema_n:
        destino = rutas.get("servicios") or rutas.get("servicios_publicos", "/servicios-publicos")
        return f"Para ver servicios ve a: {destino}\nO pídeme: «Muéstrame los servicios»."
    if "perfil" in tema_n or "cuenta" in tema_n:
        return f"Para editar tu perfil entra a: {rutas['perfil']}"
    if "invent" in tema_n and usuario.rol in (Rol.ADMINISTRADOR, Rol.EMPLEADO):
        return f"El inventario está en: {rutas['inventario']}"
    if "usuario" in tema_n and usuario.rol == Rol.ADMINISTRADOR:
        return f"La gestión de usuarios está en: {rutas['usuarios']}"
    if "dashboard" in tema_n or "estadist" in tema_n:
        if "dashboard" in rutas:
            return f"El panel de estadísticas está en: {rutas['dashboard']}"
        return "El panel de estadísticas solo está disponible para administradores y empleados."

    # Guía general según rol
    if usuario.rol == Rol.ADMINISTRADOR:
        return (
            "Guía rápida de administrador:\n"
            f"• Citas: {rutas['citas']}\n"
            f"• Historial: {rutas['historial']}\n"
            f"• Estadísticas: {rutas['dashboard']}\n"
            f"• Servicios: {rutas['servicios']}\n"
            f"• Inventario: {rutas['inventario']}\n"
            f"• Proveedores: {rutas['proveedores']}\n"
            f"• Usuarios: {rutas['usuarios']}\n"
            f"• Perfil: {rutas['perfil']}\n\n"
            "Dime qué quieres hacer (agendar, ver servicios, inventario…) y te guío."
        )
    if usuario.rol == Rol.EMPLEADO:
        return (
            "Guía rápida de empleado:\n"
            f"• Citas: {rutas['citas']}\n"
            f"• Historial: {rutas['historial']}\n"
            f"• Estadísticas: {rutas['dashboard']}\n"
            f"• Servicios: {rutas['servicios']}\n"
            f"• Inventario: {rutas['inventario']}\n"
            f"• Perfil: {rutas['perfil']}\n\n"
            "¿Sobre qué módulo necesitas ayuda?"
        )
    return (
        "Guía rápida para pacientes:\n"
        f"• Mis citas / agendar: {rutas['citas']}\n"
        f"• Historial: {rutas['historial']}\n"
        f"• Editar perfil: {rutas['perfil']}\n\n"
        "También puedo agendar o listar servicios desde aquí. ¿Qué necesitas?"
    )


def herramienta_contacto() -> str:
    c = settings.CONTACTO
    return (
        "Datos de contacto de la clínica:\n"
        f"• Teléfono / WhatsApp: {c['telefono']}\n"
        f"• Correo: {c['email']}\n"
        f"• Dirección: {c['direccion']}\n"
        f"• Horario de atención: {settings.HORARIO_APERTURA} – {settings.HORARIO_CIERRE} "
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


def _lista_pacientes_corta(limite: int = 12) -> str:
    clientes = list(
        Cliente.objects.select_related("usuario")
        .filter(usuario__isnull=False)
        .order_by("usuario__name")[:limite]
    )
    if not clientes:
        return "No hay pacientes registrados todavía."
    lineas = []
    for c in clientes:
        nombre = c.usuario.name if c.usuario else f"Cliente {c.pk}"
        email = f" — {c.usuario.email}" if c.usuario and c.usuario.email else ""
        lineas.append(f"• #{c.pk} — {nombre}{email}")
    return "\n".join(lineas)


def _buscar_cliente_por_texto(texto: str):
    """Resuelve paciente por #id cliente, id usuario, correo o nombre."""
    norm = intents._normalizar(texto or "")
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


def _resumen_agendar(estado: dict, fecha: datetime | None = None) -> str:
    lineas = ["Resumen de la cita:"]
    if estado.get("cliente_nombre"):
        lineas.append(f"• Paciente: {estado['cliente_nombre']} (#{estado.get('cliente_id')})")
    lineas.append(f"• Servicio: {estado.get('servicio_nombre') or '-'}")
    if fecha is not None:
        lineas.append(f"• Fecha: {fmt_dt_12(fecha)}")
    elif estado.get("fecha_iso"):
        try:
            lineas.append(f"• Fecha: {fmt_dt_12(datetime.fromisoformat(estado['fecha_iso']))}")
        except ValueError:
            lineas.append(f"• Fecha: {estado['fecha_iso']}")
    lineas.append("\n¿Confirmas el agendamiento? (sí / no)")
    return "\n".join(lineas)


def _agendar_para_usuario(usuario, servicio_id: int, fecha: datetime, cliente_id: int | None = None):
    if usuario.rol == Rol.CLIENTE:
        return citas_svc.agendar_como_cliente(fecha, servicio_id, usuario.pk)
    if not cliente_id:
        raise BusinessError(
            "Como administrador/empleado necesito el paciente. "
            "Indica el nombre, correo o «cliente #ID»."
        )
    return citas_svc.agendar(fecha, servicio_id, cliente_id)


def _pedir_paciente(estado: dict, conv: Conversacion, extra: str = "") -> str:
    estado["flujo"] = "agendar"
    estado["paso"] = "paciente"
    conv.estado = estado
    conv.save(update_fields=["estado", "actualizada_en"])
    msg = (
        "Para agendar como administrador/empleado necesito el **paciente**.\n"
        "Indica su nombre, correo o «cliente #ID».\n\n"
        f"Pacientes recientes:\n{_lista_pacientes_corta()}"
    )
    if extra:
        return f"{extra}\n\n{msg}"
    return msg


def _avanzar_tras_servicio(estado: dict, conv: Conversacion, servicio, texto: str) -> str:
    estado["servicio_id"] = servicio.pk
    estado["servicio_nombre"] = servicio.nombre
    estado["paso"] = "fecha"
    fecha = intents.extraer_fecha(texto)
    if fecha and fecha.hour == 0 and fecha.minute == 0 and not intents.extraer_hora(texto):
        estado["fecha_parcial"] = fecha.date().isoformat()
        conv.estado = estado
        conv.save(update_fields=["estado", "actualizada_en"])
        return (
            f"Perfecto, servicio **{servicio.nombre}**. "
            f"¿A qué hora el {fecha.strftime('%d/%m/%Y')}? (ej. 10:00 o 3 pm)"
        )
    if fecha and (intents.extraer_hora(texto) or fecha.hour or fecha.minute):
        estado["fecha_iso"] = fecha.isoformat(timespec="minutes")
        estado["paso"] = "confirmar"
        conv.estado = estado
        conv.save(update_fields=["estado", "actualizada_en"])
        return _resumen_agendar(estado, fecha)
    conv.estado = estado
    conv.save(update_fields=["estado", "actualizada_en"])
    return (
        f"Servicio **{servicio.nombre}** seleccionado. "
        "Indica fecha y hora (ej. «mañana a las 10», «25/11/2026 15:00»)."
    )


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
                    f"Pacientes disponibles:\n{_lista_pacientes_corta()}"
                )
            _asignar_paciente(estado, cli)
        # Continuar según lo que ya tengamos capturado
        if estado.get("servicio_id") and estado.get("fecha_iso"):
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
                "Indica fecha y hora (ej. «mañana a las 10»)."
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
        return _avanzar_tras_servicio(estado, conv, servicio, texto)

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
                return "Necesito la hora. Ejemplo: 10:00 o 3 pm."
        if not fecha:
            return "No entendí la fecha/hora. Prueba con «mañana a las 10» o «25/11/2026 09:00»."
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


def _flujo_cancelar(usuario, conv: Conversacion, texto: str) -> str:
    if usuario.rol != Rol.CLIENTE:
        return "La cancelación por chat está disponible para pacientes. El personal puede hacerlo en el módulo de Citas."

    estado = dict(conv.estado or {})
    norm = intents._normalizar(texto)
    m = re.search(r"#?\s*(\d+)", texto or "")
    cita_id = int(m.group(1)) if m else estado.get("cita_id")

    if not cita_id:
        citas = list(citas_svc.buscar_activas(usuario_id=usuario.pk)[:8])
        if not citas:
            conv.estado = {}
            conv.save(update_fields=["estado", "actualizada_en"])
            return "No tienes citas activas para cancelar."
        estado = {"flujo": "cancelar", "paso": "elegir"}
        conv.estado = estado
        conv.save(update_fields=["estado", "actualizada_en"])
        lineas = ["¿Cuál cita deseas cancelar? Indica el número:\n"]
        for c in citas:
            serv = c.servicio.nombre if c.servicio else "-"
            lineas.append(f"• #{c.pk} — {serv} — {fmt_dt_12(c.fecha_entrada)} — {c.estado}")
        return "\n".join(lineas)

    try:
        citas_svc.cancelar_como_cliente(cita_id, usuario.pk)
    except BusinessError as e:
        conv.estado = {}
        conv.save(update_fields=["estado", "actualizada_en"])
        return f"No pude cancelar la cita: {e}"
    except Exception:
        logger.exception("Error cancelando desde Claudio")
        return "Hubo un error al cancelar. Inténtalo desde Mis Citas."
    conv.estado = {}
    conv.save(update_fields=["estado", "actualizada_en"])
    return f"La cita #{cita_id} fue cancelada correctamente."


def _respuesta_desconocida(usuario) -> str:
    return (
        "No estoy seguro de haber entendido. Puedo ayudarte con:\n"
        "• Servicios y precios\n"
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
        estado["paso"] = "confirmar"
        conv.estado = estado
        conv.save(update_fields=["estado", "actualizada_en"])
        return _resumen_agendar(estado, fecha)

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
            estado["paso"] = "fecha"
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
            return (
                f"Servicio **{servicio.nombre}**. "
                "Indica fecha y hora (ej. «mañana a las 10»)."
            )
        if fecha and not servicio:
            estado["paso"] = "servicio"
            conv.estado = estado
            conv.save(update_fields=["estado", "actualizada_en"])
            lista = "\n".join(f"{i}. {s.nombre}" for i, s in enumerate(servicios, 1))
            return f"Fecha anotada. ¿Qué servicio deseas?\n{lista}"
        if servicio and fecha and not intents.extraer_hora(texto):
            return f"¿A qué hora el {fecha.strftime('%d/%m/%Y')}?"
    return None


def procesar_local(usuario, conv: Conversacion, texto: str) -> str:
    estado = conv.estado or {}
    intencion = intents.detectar_intencion(texto, estado)

    if intencion == "continuar_agendar" or (estado.get("flujo") == "agendar" and intencion == "cancelar_flujo"):
        return _flujo_agendar(usuario, conv, texto)
    if intencion == "continuar_cancelar" or (estado.get("flujo") == "cancelar"):
        return _flujo_cancelar(usuario, conv, texto)

    if intencion == "saludo":
        return f"¡Hola {usuario.name}! ¿En qué puedo ayudarte?"
    if intencion == "despedida":
        return "¡Con gusto! Si necesitas algo más, aquí estaré. Que tengas un excelente día."
    if intencion == "servicios":
        return herramienta_servicios()
    if intencion == "navegacion":
        return herramienta_navegacion(usuario, texto)
    if intencion == "contacto":
        return herramienta_contacto()
    if intencion == "perfil":
        return herramienta_navegacion(usuario, "perfil")
    if intencion == "mis_citas":
        return herramienta_mis_citas(usuario)
    if intencion == "cancelar":
        return _flujo_cancelar(usuario, conv, texto)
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
        f"Horario: {settings.HORARIO_APERTURA}-{settings.HORARIO_CIERRE}. "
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
                if sid and fecha_iso:
                    estado["paso"] = "confirmar"
                    conv.estado = estado
                    conv.save(update_fields=["estado", "actualizada_en"])
                    fecha = datetime.fromisoformat(fecha_iso)
                    return _resumen_agendar(estado, fecha)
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

    # Si hay flujo activo, priorizar NLU local (estado conversacional)
    if (conv.estado or {}).get("flujo"):
        respuesta = procesar_local(usuario, conv, texto)
    else:
        msgs = list(conv.mensajes.order_by("creado_en"))
        respuesta = _llamar_llm(usuario, conv, texto, msgs[:-1])  # sin el recién guardado duplicado en LLM ok
        if not respuesta:
            respuesta = procesar_local(usuario, conv, texto)

    asistente = _guardar(conv, Mensaje.Rol.ASISTENTE, respuesta)
    conv.actualizada_en = timezone.now()
    conv.save(update_fields=["actualizada_en"])
    return {"mensaje": serializar_mensaje(asistente), "estado": conv.estado or {}}
