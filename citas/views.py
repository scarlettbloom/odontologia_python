"""Controladores de citas. Un único conjunto de vistas atiende /admin/** y /empleado/** (antes 2 controladores duplicados)."""
import calendar
from functools import wraps
from datetime import datetime, time, timedelta

from django.core import signing
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import Cliente, Rol
from core import reportes
from core.decorators import rol_requerido
from core.exceptions import BusinessError
from core.utils import flash_error, flash_ok, fmt_dt_12, parse_datetime_local, parse_entero, parse_fecha
from servicios.models import Servicio

from . import services
from .models import Cita, EstadoCita, Doctor

PANELES = {"admin": Rol.ADMINISTRADOR, "empleado": Rol.EMPLEADO, "cliente": Rol.CLIENTE}
MESES_ES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
DIAS_SEMANA_ES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def por_panel(vista):
    """Restringe la vista al rol del panel de la URL (/admin -> administrador, /empleado -> empleado)."""

    @wraps(vista)
    def envoltura(request, panel, *args, **kwargs):
        return rol_requerido(PANELES[panel])(vista)(request, panel, *args, **kwargs)

    return envoltura


def _filtros(g):
    return dict(cliente_id=parse_entero(g.get("clienteId")), servicio_id=parse_entero(g.get("servicioId")),
                desde=parse_fecha(g.get("fechaDesde")), hasta=parse_fecha(g.get("fechaHasta")),
                estado=g.get("estado") or None, busqueda=g.get("search", ""))


def _clientes():
    return sorted(
        Cliente.objects.select_related("usuario").filter(usuario__rol=Rol.CLIENTE),
        key=lambda c: c.usuario.name,
    )


def _ctx_panel(request, panel, citas, cita_editar=None):
    return {"citas": citas, "panel": panel, "base_url": f"/{panel}/citas", "clientes": _clientes(),
            "servicios": Servicio.objects.order_by("nombre"), "estados": EstadoCita.choices,
            "doctores": services.listar_doctores().prefetch_related("servicios"), "f": request.GET,
            "cita_editar": cita_editar}


# ── Admin / Empleado ────────────────────────────────────────────────
@por_panel
def citas_lista(request, panel):
    if request.method == "POST":
        p = request.POST
        try:
            id_doctor = parse_entero(p.get("iddoctor"))
            services.agendar(parse_datetime_local(p.get("fechaEntrada")), parse_entero(p.get("idservicio")),
                             parse_entero(p.get("idcliente")), p.get("estado") or None, id_doctor)
            flash_ok(request, "Cita agendada correctamente.")
        except BusinessError as e:
            flash_error(request, str(e))
        return redirect(f"/{panel}/citas")
    return render(request, "citas/lista.html", _ctx_panel(request, panel, services.buscar_activas(**_filtros(request.GET))))


@por_panel
def citas_calendario(request, panel):
    ahora = timezone.now()
    hoy = ahora.date()
    mes_param = request.GET.get("mes")
    if mes_param:
        try:
            primer_dia = datetime.strptime(mes_param, "%Y-%m").date().replace(day=1)
        except ValueError:
            flash_error(request, "Selecciona un mes válido.")
            primer_dia = hoy.replace(day=1)
    else:
        primer_dia = hoy.replace(day=1)

    siguiente_mes = (primer_dia.replace(day=28) + timedelta(days=4)).replace(day=1)
    dia_param = request.GET.get("dia")
    if dia_param:
        try:
            dia_seleccionado = datetime.strptime(dia_param, "%Y-%m-%d").date()
            if dia_seleccionado.year != primer_dia.year or dia_seleccionado.month != primer_dia.month:
                raise ValueError
        except ValueError:
            flash_error(request, "Selecciona un día válido del mes.")
            dia_seleccionado = hoy if hoy.month == primer_dia.month and hoy.year == primer_dia.year else primer_dia
    else:
        dia_seleccionado = hoy if hoy.month == primer_dia.month and hoy.year == primer_dia.year else primer_dia

    citas_mes = list(
        services.buscar_bloqueos_agenda(
            datetime.combine(primer_dia, time.min),
            datetime.combine(siguiente_mes, time.min),
        )
    )
    citas_por_dia = {}
    for cita in citas_mes:
        citas_por_dia.setdefault(cita.fecha_entrada.date(), []).append(cita)

    def disponibilidad_del_dia(fecha):
        horarios = []
        horas_ocupadas = 0
        horario = services.horario_dia(fecha)
        if horario is None:
            return horarios, horas_ocupadas
        apertura, cierre = horario
        inicio = datetime.combine(fecha, apertura)
        fin_dia = datetime.combine(fecha, cierre)
        citas_dia = citas_por_dia.get(fecha, [])

        bloque_ocupado = inicio
        while bloque_ocupado + timedelta(hours=1) <= fin_dia:
            fin_bloque = bloque_ocupado + timedelta(hours=1)
            if any(
                cita.fecha_entrada < fin_bloque and cita.fecha_salida > bloque_ocupado
                for cita in citas_dia
                if cita.fecha_entrada and cita.fecha_salida
            ):
                horas_ocupadas += 1
            bloque_ocupado = fin_bloque

        while inicio + timedelta(hours=1) <= fin_dia:
            fin = inicio + timedelta(hours=1)
            ocupado = any(
                cita.fecha_entrada < fin and cita.fecha_salida > inicio
                for cita in citas_dia
                if cita.fecha_entrada and cita.fecha_salida
            )
            if not ocupado and inicio >= ahora:
                horarios.append({
                    "inicio": inicio.strftime("%I:%M %p").lstrip("0"),
                    "fin": fin.strftime("%I:%M %p").lstrip("0"),
                    "periodo": "manana" if inicio.hour < 12 else "tarde",
                })
            inicio = fin
        return horarios, horas_ocupadas

    semanas = []
    disponibilidad_mes = {}
    for semana in calendar.Calendar(firstweekday=0).monthdayscalendar(primer_dia.year, primer_dia.month):
        dias = []
        for numero in semana:
            if not numero:
                dias.append({"numero": None})
                continue
            fecha = primer_dia.replace(day=numero)
            horarios_libres, horas_ocupadas = disponibilidad_del_dia(fecha)
            disponibilidad_mes[fecha] = (horarios_libres, horas_ocupadas)
            dias.append({
                "numero": numero,
                "fecha": fecha.isoformat(),
                "seleccionado": fecha == dia_seleccionado,
                "es_hoy": fecha == hoy,
                "cerrado": services.horario_dia(fecha) is None,
                "horas_libres": len(horarios_libres),
                "horas_ocupadas": horas_ocupadas,
            })
        semanas.append(dias)

    if dia_seleccionado in disponibilidad_mes:
        horarios_libres, horas_ocupadas = disponibilidad_mes[dia_seleccionado]
    else:
        horarios_libres, horas_ocupadas = disponibilidad_del_dia(dia_seleccionado)
    citas_ocupadas = citas_por_dia.get(dia_seleccionado, [])
    mes_anterior = (primer_dia - timedelta(days=1)).replace(day=1)
    return render(request, "citas/calendario.html", {
        "panel": panel,
        "base_url": f"/{panel}/citas",
        "mes_clave": primer_dia.strftime("%Y-%m"),
        "mes_nombre": f"{MESES_ES[primer_dia.month - 1].capitalize()} {primer_dia.year}",
        "mes_anterior": mes_anterior.strftime("%Y-%m"),
        "mes_siguiente": siguiente_mes.strftime("%Y-%m"),
        "dias_semana": ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"),
        "semanas": semanas,
        "dia_seleccionado": dia_seleccionado,
        "dia_seleccionado_nombre": (
            f"{DIAS_SEMANA_ES[dia_seleccionado.weekday()].capitalize()} "
            f"{dia_seleccionado.day} de {MESES_ES[dia_seleccionado.month - 1]}"
        ),
        "dia_pasado": dia_seleccionado < hoy,
        "dia_cerrado": services.horario_dia(dia_seleccionado) is None,
        "citas_libres": horarios_libres,
        "citas_libres_manana": [horario for horario in horarios_libres if horario["periodo"] == "manana"],
        "citas_libres_tarde": [horario for horario in horarios_libres if horario["periodo"] == "tarde"],
        "citas_ocupadas": citas_ocupadas,
        "citas_ocupadas_manana": [cita for cita in citas_ocupadas if cita.fecha_entrada.hour < 12],
        "citas_ocupadas_tarde": [cita for cita in citas_ocupadas if cita.fecha_entrada.hour >= 12],
        "horas_ocupadas": horas_ocupadas,
    })


@por_panel
def cita_editar(request, panel, id_cita):
    return render(request, "citas/lista.html",
                  _ctx_panel(request, panel, services.buscar_activas(), cita_editar=services.obtener(id_cita)))


@por_panel
def cita_detalle(request, panel, id_cita):
    """PUT = actualizar, DELETE = eliminar (formularios con _method)."""
    if request.method == "PUT":
        p = request.POST
        try:
            id_doctor = parse_entero(p.get("iddoctor"))
            services.actualizar(id_cita, parse_datetime_local(p.get("fechaEntrada")), parse_entero(p.get("idservicio")),
                                parse_entero(p.get("idcliente")), p.get("estado") or None, id_doctor)
            flash_ok(request, "Cita actualizada correctamente.")
        except BusinessError as e:
            flash_error(request, str(e))
    elif request.method == "DELETE":
        services.eliminar(id_cita)
        flash_ok(request, "Cita eliminada correctamente.")
    return redirect(f"/{panel}/citas")


def _filas_staff(citas):
    return [[c.pk, c.cliente.usuario.name if c.cliente and c.cliente.usuario else "-",
             c.servicio.nombre if c.servicio else "-", c.doctor.nombre_completo if c.doctor else "-", fmt_dt_12(c.fecha_entrada), c.estado] for c in citas]


def _criterios(g, con_cliente=True):
    base = dict(Búsqueda=g.get("search"), Servicio=g.get("servicioId"), Desde=g.get("fechaDesde"),
                Hasta=g.get("fechaHasta"), Estado=g.get("estado"))
    if con_cliente:
        base["Cliente"] = g.get("clienteId")
    return reportes.filtros(**base)


@por_panel
def citas_reporte(request, panel, formato):
    citas = services.buscar_activas(**_filtros(request.GET))
    return reportes.respuesta_reporte(formato, "Reporte de citas", ["ID", "Paciente", "Servicio", "Doctor", "Entrada", "Estado"],
                                      _filas_staff(citas), _criterios(request.GET), "citas")


@por_panel
def cita_pdf(request, panel, id_cita):
    r = HttpResponse(reportes.pdf_cita(services.obtener(id_cita)), content_type="application/pdf")
    r["Content-Disposition"] = f'inline; filename="cita_{id_cita}.pdf"'
    return r


@por_panel
def cita_excel(request, panel, id_cita):
    r = HttpResponse(reportes.excel_factura(services.obtener(id_cita)), content_type=reportes.MIME_XLSX)
    r["Content-Disposition"] = f'attachment; filename="Factura_{id_cita}.xlsx"'
    return r


@por_panel
def historial_lista(request, panel):
    return render(request, "citas/historial.html", {
        "citas": services.buscar_historial(**_filtros(request.GET)), "panel": panel, "base_url": f"/{panel}/historial-citas",
        "clientes": _clientes(), "servicios": Servicio.objects.order_by("nombre"), "f": request.GET,
        "estados": [e for e in EstadoCita.choices if e[0] in (EstadoCita.ATENDIDA, EstadoCita.CANCELADA)]})


@por_panel
def historial_restaurar(request, panel, id_cita):
    if request.method == "POST":
        try:
            services.restaurar(id_cita)
            flash_ok(request, "Cita restaurada correctamente. Volvió al listado como pendiente.")
        except BusinessError as e:
            flash_error(request, str(e))
    return redirect(f"/{panel}/historial-citas")


@por_panel
def historial_detalle(request, panel, id_cita):
    if request.method == "DELETE":
        services.eliminar(id_cita)
        flash_ok(request, "Cita eliminada correctamente.")
    return redirect(f"/{panel}/historial-citas")

@por_panel
def historial_detalle(request, panel, id_cita):
    if request.method == "DELETE":
        services.eliminar(id_cita)
        flash_ok(request, "Cita eliminada correctamente.")
    return redirect(f"/{panel}/historial-citas")

@por_panel
def historial_reporte(request, panel, formato):
    citas = services.buscar_historial(**_filtros(request.GET))
    return reportes.respuesta_reporte(formato, "Reporte de historial de citas",
                                      ["ID", "Paciente", "Servicio", "Doctor", "Entrada", "Estado"], _filas_staff(citas),
                                      _criterios(request.GET), "historial-citas")


# ── Doctores ─────────────────────────────────────────────────────────
def _render_doctores(request, panel, doctor=None, abrir_crear=False, form_data=None, error=None):
    selected_service_ids = (
        form_data.getlist("servicios") if form_data is not None
        else list(doctor.servicios.values_list("pk", flat=True)) if doctor else []
    )
    return render(request, "citas/doctores.html", {
        "doctores": services.buscar_doctores(
            search=request.GET.get("search", ""),
            servicio_id=parse_entero(request.GET.get("servicioId")),
            activo=request.GET.get("activo", ""),
            verificado=request.GET.get("verificado", ""),
        ),
        "servicios_disponibles": Servicio.objects.order_by("nombre"),
        "panel": panel, "base_url": f"/{panel}/doctores", "doctor_form": doctor,
        "f": request.GET,
        "abrir_crear": abrir_crear, "form_data": form_data, "error_form": error,
        "selected_service_ids": [str(pk) for pk in selected_service_ids],
    })


@por_panel
def doctores_lista(request, panel):
    return _render_doctores(request, panel)


def _filas_doctores(doctores):
    return [[d.pk, d.nombre_completo, ", ".join(s.nombre for s in d.servicios.all()) or "Sin servicios",
             d.email, d.telefono or "-", d.rethus or "-", "Activo" if d.activo else "Inactivo",
             "Verificado" if d.email_verificado else "Pendiente"] for d in doctores]


@por_panel
def doctores_reporte(request, panel, formato):
    doctores = services.buscar_doctores(
        search=request.GET.get("search", ""), servicio_id=parse_entero(request.GET.get("servicioId")),
        activo=request.GET.get("activo", ""), verificado=request.GET.get("verificado", ""),
    )
    g = request.GET
    return reportes.respuesta_reporte(
        formato, "Reporte de doctores",
        ["ID", "Doctor", "Servicios", "Correo", "Teléfono", "ReTHUS", "Estado", "Verificación"],
        _filas_doctores(doctores),
        reportes.filtros(Búsqueda=g.get("search"), Servicio=g.get("servicioId"),
                         Estado=g.get("activo"), Verificación=g.get("verificado")),
        "doctores",
    )


@por_panel
def doctor_crear(request, panel):
    if request.method == "POST":
        p = request.POST
        try:
            doctor = services.crear_doctor(
                nombre=p.get("nombre"),
                apellido=p.get("apellido"),
                email=p.get("email"),
                telefono=p.get("telefono") or None,
                servicio_ids=p.getlist("servicios"), rethus=p.get("rethus") or None,
            )
            if services.reenviar_verificacion_doctor(doctor.pk, request):
                flash_ok(request, "Doctor creado. Se envió un enlace de verificación a su correo.")
            else:
                flash_error(request, "Doctor creado, pero no se pudo enviar el enlace de verificación.")
        except BusinessError as e:
            return _render_doctores(request, panel, abrir_crear=True, form_data=p, error=str(e))
        return redirect(f"/{panel}/doctores")
    return _render_doctores(request, panel, abrir_crear=True)


@por_panel
def doctor_editar(request, panel, id_doctor):
    doctor = services.obtener_doctor(id_doctor)
    if request.method == "POST":
        p = request.POST
        try:
            email_cambio = doctor.email.lower() != (p.get("email") or "").strip().lower()
            doctor = services.actualizar_doctor(
                id_doctor,
                nombre=p.get("nombre"),
                apellido=p.get("apellido"),
                email=p.get("email"),
                telefono=p.get("telefono") or None,
                servicio_ids=p.getlist("servicios"), rethus=p.get("rethus") or None,
                activo=p.get("activo") == "on"
            )
            if email_cambio or not doctor.email_verificado:
                if services.reenviar_verificacion_doctor(doctor.pk, request):
                    flash_ok(request, "Doctor actualizado. Se envió un enlace de verificación a su correo.")
                else:
                    flash_error(request, "Doctor actualizado, pero no se pudo enviar el correo.")
            else:
                flash_ok(request, "Doctor actualizado correctamente.")
        except BusinessError as e:
            return _render_doctores(request, panel, doctor=doctor, form_data=p, error=str(e))
        return redirect(f"/{panel}/doctores")
    return _render_doctores(request, panel, doctor=doctor)


@por_panel
def doctor_cambiar_estado(request, panel, id_doctor):
    if request.method == "POST":
        doctor = services.cambiar_estado_doctor(id_doctor)
        flash_ok(request, f"Doctor {'activado' if doctor.activo else 'desactivado'} correctamente.")
    return redirect(f"/{panel}/doctores")


@por_panel
def doctor_eliminar(request, panel, id_doctor):
    if request.method == "POST":
        try:
            services.eliminar_doctor(id_doctor)
            flash_ok(request, "Doctor eliminado correctamente.")
        except BusinessError as e:
            flash_error(request, str(e))
    return redirect(f"/{panel}/doctores")


@por_panel
@require_POST
def doctor_verificacion_reenviar(request, panel, id_doctor):
    resultado = services.reenviar_verificacion_doctor(id_doctor, request)
    if resultado is None:
        flash_ok(request, "El correo del doctor ya está verificado y la bienvenida fue enviada.")
    elif resultado:
        doctor = services.obtener_doctor(id_doctor)
        if doctor.email_verificado:
            doctor.bienvenida_enviada = True
            doctor.save(update_fields=["bienvenida_enviada", "updated_at"])
            flash_ok(request, "Se reenvió la bienvenida al doctor.")
        else:
            flash_ok(request, "Se envió un nuevo enlace de verificación al correo del doctor.")
    else:
        flash_error(request, "No se pudo enviar el correo. Revisa la configuración del servicio de correo.")
    return redirect(f"/{panel}/doctores")


@require_http_methods(["GET", "POST"])
def doctor_verificar_email(request, token):
    try:
        datos = signing.loads(
            token,
            salt="citas.verificar_email_doctor",
            max_age=7 * 24 * 60 * 60,
        )
        doctor = Doctor.objects.get(pk=datos["doctor_id"], email=datos["email"])
    except (signing.BadSignature, KeyError, TypeError, ValueError, Doctor.DoesNotExist):
        return render(
            request,
            "citas/verificacion_doctor.html",
            {
                "verificado": False,
                "mensaje": "El enlace de verificación no es válido o ya venció. Solicita uno nuevo al consultorio.",
            },
            status=400,
        )

    if request.method == "GET":
        return render(
            request,
            "citas/verificacion_doctor.html",
            {
                "confirmar": True,
                "token": token,
                "mensaje": f"Confirma que {doctor.email} te pertenece para recibir notificaciones de citas.",
            },
        )

    if not doctor.email_verificado:
        doctor.email_verificado = True
        doctor.save(update_fields=["email_verificado", "updated_at"])
    if not doctor.bienvenida_enviada:
        from core.emails import enviar_bienvenida_doctor

        if enviar_bienvenida_doctor(doctor):
            doctor.bienvenida_enviada = True
            doctor.save(update_fields=["bienvenida_enviada", "updated_at"])
    return render(
        request,
        "citas/verificacion_doctor.html",
        {
            "verificado": True,
            "mensaje": "Correo verificado correctamente. Recibirás los avisos de tus citas asignadas.",
        },
    )


# ── Portal del cliente ──────────────────────────────────────────────
def _filtros_cliente(g):
    f = _filtros(g)
    f.pop("cliente_id")
    return f


def _ctx_cliente(request, citas, cita_editar=None):
    return {"citas": citas, "servicios": Servicio.objects.order_by("nombre"), "estados": EstadoCita.choices,
            "doctores": services.listar_doctores().prefetch_related("servicios"), "f": request.GET,
            "cita_editar": cita_editar}


@rol_requerido(Rol.CLIENTE)
def cliente_citas(request):
    if request.method == "POST":
        try:
            services.agendar_como_cliente(parse_datetime_local(request.POST.get("fechaEntrada")),
                                          parse_entero(request.POST.get("idservicio")), request.user.pk,
                                          parse_entero(request.POST.get("iddoctor")))
            flash_ok(request, "Tu cita fue agendada correctamente.")
        except BusinessError as e:
            flash_error(request, str(e))
        return redirect("/cliente/citas")
    citas = services.buscar_activas(usuario_id=request.user.pk, **_filtros_cliente(request.GET))
    return render(request, "cliente/citas.html", _ctx_cliente(request, citas))


@rol_requerido(Rol.CLIENTE)
def cliente_editar(request, id_cita):
    cita = services.obtener(id_cita)
    services.validar_propietario(cita, request.user.pk)  # solo citas propias
    return render(request, "cliente/citas.html",
                  _ctx_cliente(request, services.buscar_activas(usuario_id=request.user.pk), cita_editar=cita))


@rol_requerido(Rol.CLIENTE)
def cliente_detalle(request, id_cita):
    """PUT = reprogramar (vuelve a PENDIENTE); DELETE = cancelar."""
    try:
        if request.method == "PUT":
            services.actualizar_como_cliente(id_cita, parse_datetime_local(request.POST.get("fechaEntrada")),
                                             parse_entero(request.POST.get("idservicio")), request.user.pk,
                                             parse_entero(request.POST.get("iddoctor")))
            flash_ok(request, "Tu cita fue actualizada correctamente.")
        elif request.method == "DELETE":
            services.cancelar_como_cliente(id_cita, request.user.pk)
            flash_ok(request, "La cita fue cancelada correctamente.")
    except BusinessError as e:
        flash_error(request, str(e))
    return redirect("/cliente/citas")


@rol_requerido(Rol.CLIENTE)
def cliente_pdf(request, id_cita):
    cita = services.obtener(id_cita)
    services.validar_propietario(cita, request.user.pk)
    r = HttpResponse(reportes.pdf_cita(cita), content_type="application/pdf")
    r["Content-Disposition"] = f'inline; filename="cita_{id_cita}.pdf"'
    return r


def _filas_cliente(citas):
    return [[c.pk, c.servicio.nombre if c.servicio else "-", c.doctor.nombre_completo if c.doctor else "-",
             fmt_dt_12(c.fecha_entrada), c.estado] for c in citas]


@rol_requerido(Rol.CLIENTE)
def cliente_reporte(request, formato):
    citas = services.buscar_activas(usuario_id=request.user.pk, **_filtros_cliente(request.GET))
    return reportes.respuesta_reporte(formato, "Reporte de mis citas", ["ID", "Servicio", "Doctor", "Entrada", "Estado"],
                                      _filas_cliente(citas), _criterios(request.GET, False), "mis-citas")


@rol_requerido(Rol.CLIENTE)
def cliente_historial(request):
    citas = services.buscar_historial(usuario_id=request.user.pk, **_filtros_cliente(request.GET))
    return render(request, "cliente/historial.html", {
        "citas": citas, "servicios": Servicio.objects.order_by("nombre"), "f": request.GET,
        "estados": [e for e in EstadoCita.choices if e[0] in (EstadoCita.ATENDIDA, EstadoCita.CANCELADA)]})


@rol_requerido(Rol.CLIENTE)
def cliente_historial_reporte(request, formato):
    citas = services.buscar_historial(usuario_id=request.user.pk, **_filtros_cliente(request.GET))
    return reportes.respuesta_reporte(formato, "Reporte de mi historial de citas", ["ID", "Servicio", "Doctor", "Entrada", "Estado"],
                                      _filas_cliente(citas), _criterios(request.GET, False), "mi-historial")
