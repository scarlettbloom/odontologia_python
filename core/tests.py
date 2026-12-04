"""Pruebas de las reglas de negocio migradas desde Spring (citas, usuarios, inventario, seguridad)."""
from io import BytesIO
from datetime import datetime, time, timedelta
from decimal import Decimal

import bcrypt
from allauth.account.models import EmailAddress
from django.core import mail
from django.test import Client, TestCase
from django.utils import timezone
from openpyxl import load_workbook

from accounts import services as usuarios
from accounts.models import Cliente, Rol, Usuario
from citas import services as citas
from citas.models import Cita, Doctor, EstadoCita
from core.exceptions import BusinessError
from inventario import services as inv
from inventario.models import Inventario
from servicios.models import Servicio


def manana(hora=10):
    fecha = timezone.now() + timedelta(days=1)
    while fecha.weekday() >= 5:
        fecha += timedelta(days=1)
    return fecha.replace(hour=hora, minute=0, second=0, microsecond=0)


class Base(TestCase):
    def setUp(self):
        self.servicio = Servicio.objects.create(nombre="Limpieza", costo=Decimal("120000"))
        self.admin = Usuario.objects.create_user("admin@x.com", "Clave*123", name="Admin", rol=Rol.ADMINISTRADOR)
        self.emp = Usuario.objects.create_user("emp@x.com", "Clave*123", name="Emp", rol=Rol.EMPLEADO)
        self.u1 = Usuario.objects.create_user("c1@x.com", "Clave*123", name="Cliente Uno", rol=Rol.CLIENTE)
        self.u2 = Usuario.objects.create_user("c2@x.com", "Clave*123", name="Cliente Dos", rol=Rol.CLIENTE)
        for usuario in (self.admin, self.emp, self.u1, self.u2):
            EmailAddress.objects.update_or_create(
                user=usuario,
                email=usuario.email,
                defaults={"primary": True, "verified": True},
            )
        self.c1, self.c2 = Cliente.objects.create(usuario=self.u1), Cliente.objects.create(usuario=self.u2)
        self.doctor = Doctor.objects.create(
            nombre="Ana",
            apellido="Doctora",
            email="doctor-base@example.com",
            email_verificado=True,
        )


class ReglasCitas(Base):
    def test_duracion_una_hora(self):
        c = citas.agendar(manana(10), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)
        self.assertEqual(c.fecha_salida - c.fecha_entrada, timedelta(hours=1))
        self.assertEqual(c.estado, EstadoCita.PENDIENTE)

    def test_fecha_pasada(self):
        with self.assertRaisesMessage(BusinessError, "fecha pasada"):
            citas.agendar(timezone.now() - timedelta(days=1), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)

    def test_fuera_de_horario(self):
        with self.assertRaisesMessage(BusinessError, "horario laboral"):
            citas.agendar(manana(5), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)
        with self.assertRaisesMessage(
            BusinessError, "La cita terminaría después del horario de atención, que finaliza a las 7:00 PM."
        ):
            citas.agendar(manana(19), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)
        citas.agendar(manana(18), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)  # 18:00-19:00 es válido

    def test_regla_agenda_rechaza_inicio_fuera_de_hora_exacta(self):
        entrada = manana(10).replace(minute=30)

        with self.assertRaisesMessage(BusinessError, "hora exacta"):
            citas.validar_reglas_agenda(entrada, entrada + timedelta(hours=1))

    def test_solapamiento_informa_disponibilidad(self):
        doctor = Doctor.objects.create(
            nombre="Ana",
            apellido="Doctora",
            email="doctora@example.com",
        )
        entrada = manana(10)
        Cita.objects.create(
            fecha_entrada=entrada,
            fecha_salida=entrada + timedelta(hours=1),
            estado=EstadoCita.PENDIENTE,
            cliente=self.c1,
            servicio=self.servicio,
            doctor=doctor,
        )
        with self.assertRaises(BusinessError) as ctx:
            citas.validar_reglas_agenda(entrada, entrada + timedelta(hours=1), id_doctor=doctor.pk)
        self.assertIn("Disponible desde", str(ctx.exception))
        self.assertIn("11:00", str(ctx.exception))
        citas.validar_reglas_agenda(
            entrada + timedelta(hours=1),
            entrada + timedelta(hours=2),
            id_doctor=doctor.pk,
        )

    def test_editar_no_choca_consigo_misma(self):
        c = citas.agendar(manana(10), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)
        citas.actualizar(c.pk, manana(10), self.servicio.pk, self.c1.pk, EstadoCita.PENDIENTE, id_doctor=self.doctor.pk)

    def test_correo_solo_en_transicion(self):
        c = citas.agendar(manana(10), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)
        citas.actualizar(c.pk, manana(10), self.servicio.pk, self.c1.pk, EstadoCita.CONFIRMADA, id_doctor=self.doctor.pk)
        self.assertEqual(len(mail.outbox), 3)
        self.assertEqual(mail.outbox[0].subject, "Confirmación de cita odontológica")
        self.assertEqual(mail.outbox[0].to, [self.u1.email])
        self.assertTrue(any(a[0] == "cita.ics" for a in mail.outbox[0].attachments))
        avisos_equipo = mail.outbox[1:]
        self.assertEqual({mensaje.to[0] for mensaje in avisos_equipo}, {self.emp.email, self.doctor.email})
        for mensaje in avisos_equipo:
            self.assertEqual(mensaje.subject, "Cita confirmada para un cliente")
            contenido = mensaje.alternatives[0][0]
            self.assertIn("Cliente Uno", contenido)
            self.assertIn("Limpieza", contenido)
            self.assertIn(manana(10).strftime("%d/%m/%Y"), contenido)
            self.assertIn("calendar.google.com/calendar/render", contenido)
            ics = next(adjunto for adjunto in mensaje.attachments if adjunto[0] == "cita.ics")
            self.assertEqual(ics[2], "text/calendar")
            self.assertIn("BEGIN:VCALENDAR", ics[1])
        citas.actualizar(c.pk, manana(10), self.servicio.pk, self.c1.pk, EstadoCita.CONFIRMADA, id_doctor=self.doctor.pk)  # CONFIRMADA -> CONFIRMADA
        self.assertEqual(len(mail.outbox), 3)
        citas.actualizar(c.pk, manana(10), self.servicio.pk, self.c1.pk, EstadoCita.CANCELADA, id_doctor=self.doctor.pk)
        self.assertEqual(len(mail.outbox), 6)
        self.assertIsNotNone(Cita.objects.get(pk=c.pk).fecha_cancelacion)

    def test_notificaciones_cita_solo_llegan_a_correos_verificados(self):
        EmailAddress.objects.filter(user=self.u1).update(verified=False)
        cita = citas.agendar(manana(10), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)

        citas.actualizar(cita.pk, manana(10), self.servicio.pk, self.c1.pk, EstadoCita.CONFIRMADA,
                         id_doctor=self.doctor.pk)

        self.assertEqual({mensaje.to[0] for mensaje in mail.outbox}, {self.emp.email, self.doctor.email})
        self.assertNotIn(self.u1.email, {mensaje.to[0] for mensaje in mail.outbox})
        self.assertNotIn(self.admin.email, {mensaje.to[0] for mensaje in mail.outbox})
        mail.outbox.clear()

        EmailAddress.objects.filter(user=self.emp).update(verified=False)
        self.doctor.email_verificado = False
        self.doctor.save(update_fields=["email_verificado"])
        citas.actualizar(cita.pk, manana(10), self.servicio.pk, self.c1.pk, EstadoCita.CANCELADA,
                         id_doctor=self.doctor.pk)

        self.assertEqual(mail.outbox, [])

    def test_horario_cancelado_se_libera_despues_de_diez_minutos(self):
        entrada = manana(10)
        cancelada = Cita.objects.create(
            fecha_entrada=entrada,
            fecha_salida=entrada + timedelta(hours=1),
            fecha_cancelacion=timezone.now() - timedelta(minutes=9),
            estado=EstadoCita.CANCELADA,
            cliente=self.c1,
            servicio=self.servicio,
            doctor=self.doctor,
        )

        with self.assertRaisesMessage(BusinessError, "Esta hora esta ocupada"):
            citas.agendar(entrada, self.servicio.pk, self.c2.pk, id_doctor=self.doctor.pk)

        Cita.objects.filter(pk=cancelada.pk).update(
            fecha_cancelacion=timezone.now() - timedelta(minutes=11)
        )
        cita_nueva = citas.agendar(entrada, self.servicio.pk, self.c2.pk, id_doctor=self.doctor.pk)
        self.assertEqual(cita_nueva.fecha_entrada, entrada)

    def test_cita_atendida_sigue_bloqueando_el_horario(self):
        entrada = manana(12)
        Cita.objects.create(
            fecha_entrada=entrada,
            fecha_salida=entrada + timedelta(hours=1),
            estado=EstadoCita.ATENDIDA,
            cliente=self.c1,
            servicio=self.servicio,
            doctor=self.doctor,
        )

        with self.assertRaisesMessage(BusinessError, "Esta hora esta ocupada"):
            citas.agendar(entrada, self.servicio.pk, self.c2.pk, id_doctor=self.doctor.pk)

    def test_calendario_muestra_bloques_libres_y_citas_ocupadas(self):
        hoy = timezone.now().date()
        dias_hasta_semana = min((dia - hoy.weekday()) % 7 or 7 for dia in range(5))
        entrada = datetime.combine(hoy + timedelta(days=dias_hasta_semana), time(10))
        doctor = Doctor.objects.create(
            nombre="Ana",
            apellido="Doctora",
            email="doctora@example.com",
        )
        otro_doctor = Doctor.objects.create(
            nombre="Luis",
            apellido="Odontólogo",
            email="odontologo@example.com",
        )
        for cliente, doctor_cita in ((self.c1, doctor), (self.c2, otro_doctor)):
            Cita.objects.create(
                fecha_entrada=entrada,
                fecha_salida=entrada + timedelta(hours=1),
                estado=EstadoCita.PENDIENTE,
                cliente=cliente,
                servicio=self.servicio,
                doctor=doctor_cita,
            )
        Cita.objects.create(
            fecha_entrada=entrada.replace(hour=13),
            fecha_salida=entrada.replace(hour=14),
            estado=EstadoCita.PENDIENTE,
            cliente=self.c1,
            servicio=self.servicio,
            doctor=doctor,
        )
        self.client.force_login(self.admin, backend="accounts.backends.UsuarioBackend")

        respuesta = self.client.get(
            f"/admin/citas/calendario?mes={entrada:%Y-%m}&dia={entrada:%Y-%m-%d}"
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(len(respuesta.context["citas_libres"]), 9)
        self.assertEqual(len(respuesta.context["citas_libres_manana"]), 3)
        self.assertEqual(len(respuesta.context["citas_libres_tarde"]), 6)
        self.assertEqual(respuesta.context["horas_ocupadas"], 2)
        self.assertEqual(len(respuesta.context["citas_ocupadas"]), 3)
        self.assertEqual(len(respuesta.context["citas_ocupadas_manana"]), 2)
        self.assertEqual(len(respuesta.context["citas_ocupadas_tarde"]), 1)
        self.assertContains(respuesta, "Horarios de inicio libres")
        self.assertNotContains(respuesta, "inicios disponibles son cada 30 minutos")
        self.assertContains(respuesta, "Horas Ocupadas")
        self.assertContains(respuesta, "Mañana")
        self.assertContains(respuesta, "Tarde")

        dia_pasado = timezone.now().date() - timedelta(days=1)
        respuesta_sin_horarios = self.client.get(
            f"/admin/citas/calendario?mes={dia_pasado:%Y-%m}&dia={dia_pasado:%Y-%m-%d}"
        )
        self.assertNotContains(respuesta_sin_horarios, "Mañana")
        self.assertNotContains(respuesta_sin_horarios, "Tarde")

        self.client.force_login(self.u1, backend="accounts.backends.UsuarioBackend")
        respuesta_cliente = self.client.get(
            f"/cliente/citas/calendario?mes={entrada:%Y-%m}&dia={entrada:%Y-%m-%d}"
        )

        self.assertEqual(respuesta_cliente.status_code, 200)
        self.assertContains(respuesta_cliente, "Consulta horarios disponibles")
        self.assertContains(respuesta_cliente, "¿Ya te programaste?")
        self.assertContains(respuesta_cliente, "¡¡Agenda ya!!")
        self.assertContains(respuesta_cliente, 'href="/cliente/citas"')
        self.assertNotContains(respuesta_cliente, self.u2.name)
        contenido_cliente = respuesta_cliente.content.decode()
        self.assertLess(contenido_cliente.index("¿Ya te programaste?"), contenido_cliente.index("Horas Ocupadas"))
        self.assertContains(self.client.get("/cliente/citas"), 'href="/cliente/citas/calendario"')

    def test_restaurar_cancelada_con_cita_agendada_muestra_aviso(self):
        entrada = manana(14)
        citas.agendar(entrada, self.servicio.pk, self.c2.pk, id_doctor=self.doctor.pk)
        cancelada = Cita.objects.create(
            fecha_entrada=entrada,
            fecha_salida=entrada + timedelta(hours=1),
            estado=EstadoCita.CANCELADA,
            cliente=self.c1,
            servicio=self.servicio,
            doctor=self.doctor,
        )
        self.client.force_login(self.admin, backend="accounts.backends.UsuarioBackend")

        respuesta = self.client.post(
            f"/admin/historial-citas/{cancelada.pk}/restaurar",
            follow=True,
        )

        self.assertContains(
            respuesta,
            "Ya hay una cita agendada, no se puede restaurar",
        )
        cancelada.refresh_from_db()
        self.assertEqual(cancelada.estado, EstadoCita.CANCELADA)

    def test_cliente_crea_pendiente_sin_correo(self):
        c = citas.agendar_como_cliente(manana(10), self.servicio.pk, self.u1.pk, self.doctor.pk)
        self.assertEqual(c.estado, EstadoCita.PENDIENTE)
        self.assertEqual(len(mail.outbox), 0)

    def test_cliente_edita_y_vuelve_a_pendiente(self):
        c = citas.agendar(manana(10), self.servicio.pk, self.c1.pk, EstadoCita.CONFIRMADA, self.doctor.pk)
        c = citas.actualizar_como_cliente(c.pk, manana(12), self.servicio.pk, self.u1.pk, self.doctor.pk)
        self.assertEqual(c.estado, EstadoCita.PENDIENTE)

    def test_cancelar_confirmada_regla_2_horas(self):
        lejos = citas.agendar(manana(10), self.servicio.pk, self.c1.pk, EstadoCita.CONFIRMADA, self.doctor.pk)
        citas.cancelar_como_cliente(lejos.pk, self.u1.pk)
        cancelada = Cita.objects.get(pk=lejos.pk)
        self.assertEqual(cancelada.estado, EstadoCita.CANCELADA)
        self.assertIsNotNone(cancelada.fecha_cancelacion)
        cerca = Cita.objects.create(fecha_entrada=timezone.now() + timedelta(minutes=90), fecha_salida=timezone.now() + timedelta(minutes=150),
                                    estado=EstadoCita.CONFIRMADA, cliente=self.c1, servicio=self.servicio, doctor=self.doctor)
        with self.assertRaisesMessage(BusinessError, "2 horas antes"):
            citas.cancelar_como_cliente(cerca.pk, self.u1.pk)
        pend = Cita.objects.create(fecha_entrada=timezone.now() + timedelta(minutes=30), fecha_salida=timezone.now() + timedelta(minutes=90),
                                   estado=EstadoCita.PENDIENTE, cliente=self.c1, servicio=self.servicio, doctor=self.doctor)
        citas.cancelar_como_cliente(pend.pk, self.u1.pk)  # PENDIENTE: sin restricción
        with self.assertRaisesMessage(BusinessError, "no se puede cancelar"):
            citas.cancelar_como_cliente(pend.pk, self.u1.pk)  # ya CANCELADA

    def test_cancelacion_cliente_avisa_al_equipo_sin_confirmar_citas(self):
        cita = citas.agendar(manana(10), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)

        citas.cancelar_como_cliente(cita.pk, self.u1.pk)

        self.assertEqual(len(mail.outbox), 3)
        self.assertEqual(mail.outbox[0].to, [self.u1.email])
        avisos_equipo = mail.outbox[1:]
        self.assertEqual({mensaje.to[0] for mensaje in avisos_equipo}, {self.emp.email, self.doctor.email})
        for mensaje in avisos_equipo:
            self.assertEqual(mensaje.subject, "Un cliente canceló una cita odontológica")
            contenido = mensaje.alternatives[0][0]
            self.assertIn("Cliente Uno", contenido)
            self.assertIn("Limpieza", contenido)
            self.assertIn(manana(10).strftime("%d/%m/%Y"), contenido)
            self.assertNotEqual(mensaje.subject, "Confirmación de cita odontológica")

    def test_cliente_no_toca_citas_ajenas(self):
        from django.core.exceptions import PermissionDenied

        c = citas.agendar(manana(10), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)
        with self.assertRaises(PermissionDenied):
            citas.cancelar_como_cliente(c.pk, self.u2.pk)
        with self.assertRaises(PermissionDenied):
            citas.actualizar_como_cliente(c.pk, manana(12), self.servicio.pk, self.u2.pk, self.doctor.pk)

    def test_visibilidad_activas_e_historial(self):
        ahora = timezone.now()
        def mk(estado, dias):
            e = ahora - timedelta(days=dias)
            return Cita.objects.create(fecha_entrada=e, fecha_salida=e + timedelta(hours=1), estado=estado, cliente=self.c1, servicio=self.servicio, doctor=self.doctor)
        pend_vieja, aten_reciente, aten_vieja, canc_vieja = mk("PENDIENTE", 10), mk("ATENDIDA", 1), mk("ATENDIDA", 5), mk("CANCELADA", 5)
        activas = {c.pk for c in citas.buscar_activas()}
        self.assertEqual(activas, {pend_vieja.pk})
        self.assertEqual({c.pk for c in citas.buscar_historial()}, {aten_reciente.pk, aten_vieja.pk, canc_vieja.pk})
        self.assertEqual({c.pk for c in citas.buscar_historial(usuario_id=self.u2.pk)}, set())


class ReglasUsuarios(Base):
    def test_registro_crea_cliente_con_correo_pendiente_de_verificacion(self):
        u = usuarios.registrar_cliente("Ana", "Lopez", "ana@x.com", "3001234567", "Abc*123456")
        self.assertEqual(u.rol, Rol.CLIENTE)
        self.assertTrue(Cliente.objects.filter(usuario=u).exists())
        correo = EmailAddress.objects.get(user=u)
        self.assertTrue(correo.primary)
        self.assertFalse(correo.verified)
        self.assertEqual(len(mail.outbox), 0)
        with self.assertRaisesMessage(BusinessError, "Ya existe una cuenta"):
            usuarios.registrar_cliente("Ana", "Lopez", "ana@x.com", "3001234567", "Abc*123456")

    def test_no_eliminar_unico_admin_ni_cliente_con_citas(self):
        with self.assertRaisesMessage(BusinessError, "único administrador"):
            usuarios.eliminar(self.admin.pk)
        citas.agendar(manana(10), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)
        with self.assertRaisesMessage(BusinessError, "citas relacionadas"):
            usuarios.eliminar(self.u1.pk)
        usuarios.eliminar(self.u2.pk)
        self.assertFalse(Usuario.objects.filter(pk=self.u2.pk).exists())

    def test_toggle_estado_restricciones(self):
        with self.assertRaisesMessage(BusinessError, "tu propia cuenta"):
            usuarios.toggle_estado(self.admin.pk, self.admin.pk)
        with self.assertRaisesMessage(BusinessError, "unico administrador activo"):
            usuarios.toggle_estado(self.admin.pk, self.emp.pk)
        u = usuarios.toggle_estado(self.u1.pk, self.admin.pk)
        self.assertFalse(u.is_active)

    def test_servicio_con_citas_no_se_elimina(self):
        from servicios import services as sv

        citas.agendar(manana(10), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)
        with self.assertRaisesMessage(BusinessError, "citas relacionadas"):
            sv.eliminar(self.servicio.pk)


class Seguridad(Base):
    def test_historial_citas_admin_renderiza_sus_filtros(self):
        self.client.force_login(self.admin, backend="accounts.backends.UsuarioBackend")

        respuesta = self.client.get("/admin/historial-citas")

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Historial de Citas")

    def test_cliente_citas_renderiza_correctamente_sus_filtros(self):
        self.client.force_login(self.u1, backend="accounts.backends.UsuarioBackend")

        respuesta = self.client.get("/cliente/citas")

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Mis Citas")

    def test_formulario_admin_permite_moverse_en_el_selector_de_fecha_y_hora(self):
        self.client.force_login(self.admin, backend="accounts.backends.UsuarioBackend")

        respuesta = self.client.get("/admin/citas")

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'data-cita-hora')
        self.assertContains(respuesta, 'data-cita-cerrado hidden')
        self.assertContains(respuesta, "Horario: lunes a viernes")

    def test_login_con_hash_bcrypt_de_spring(self):
        hash_spring = bcrypt.hashpw(b"Demo123*", bcrypt.gensalt(10, prefix=b"2a")).decode()
        Usuario.objects.filter(pk=self.u1.pk).update(password=hash_spring)
        r = self.client.post("/login", {"email": "c1@x.com", "password": "Demo123*"})
        self.assertRedirects(r, "/cliente/citas", fetch_redirect_response=False)
        self.assertFalse(Usuario.objects.get(pk=self.u1.pk).password.startswith("$2"))  # re-hasheado

    def test_login_invalido_y_cuenta_inactiva(self):
        r = self.client.post("/login", {"email": "c1@x.com", "password": "mala"})
        self.assertContains(r, "Credenciales invalidas")
        usuarios.toggle_estado(self.u1.pk, self.admin.pk)
        r = self.client.post("/login", {"email": "c1@x.com", "password": "Clave*123"})
        self.assertContains(r, "desactivada")

    def test_acceso_por_rol(self):
        self.client.force_login(self.u1, backend="accounts.backends.UsuarioBackend")
        for ruta in ("/admin/citas", "/admin/usuarios", "/inventario", "/servicios", "/empleado/citas"):
            self.assertEqual(self.client.get(ruta).status_code, 403, ruta)
        self.assertEqual(self.client.get("/cliente/citas").status_code, 200)
        self.client.force_login(self.emp, backend="accounts.backends.UsuarioBackend")
        self.assertEqual(self.client.get("/inventario").status_code, 200)
        self.assertEqual(self.client.get("/empleado/citas").status_code, 200)
        self.assertEqual(self.client.get("/admin/citas").status_code, 403)
        self.assertEqual(self.client.get("/admin/proveedores").status_code, 403)

    def test_historial_cliente_muestra_aviso_si_cancelo_por_error(self):
        self.client.force_login(self.u1, backend="accounts.backends.UsuarioBackend")

        respuesta = self.client.get("/cliente/historial-citas")

        self.assertContains(
            respuesta,
            "Si cancelo su cita por error, contacte con el 318 5377946.",
        )

    def test_anonimo_redirige_a_login(self):
        r = self.client.get("/admin/citas")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r["Location"].startswith("/login"))

    def test_sesion_activa_redirige_desde_paginas_publicas(self):
        self.client.force_login(self.admin, backend="accounts.backends.UsuarioBackend")
        self.assertRedirects(self.client.get("/login"), "/admin/citas", fetch_redirect_response=False)

    def test_api_auth_jwt(self):
        r = self.client.post("/api/auth/login", {"email": "c1@x.com", "password": "Clave*123"}, content_type="application/json")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual((d["rol"], d["redirectUrl"]), ("CLIENTE", "/cliente/citas"))
        from accounts.jwt import usuario_desde_token

        self.assertEqual(usuario_desde_token(d["token"]).pk, self.u1.pk)
        self.assertEqual(self.client.post("/api/auth/login", {"email": "c1@x.com", "password": "x"}, content_type="application/json").status_code, 401)

    def test_registro_validaciones(self):
        r = self.client.post("/register", {"nombre": "Ana", "apellido": "L", "email": "a@x.com", "telefono": "123", "password": "abcdef"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Usuario.objects.filter(email="a@x.com").exists())
        r = self.client.post("/register", {"nombre": "Ana", "apellido": "Lopez", "email": "a@x.com", "telefono": "3001234567", "password": "Abc*123456"})
        self.assertContains(r, "Por favor, verifica tu correo")
        self.assertFalse(EmailAddress.objects.filter(email="a@x.com", verified=True).exists())


class Flujos(Base):
    """Formularios HTML con _method=put/delete/patch (HiddenHttpMethodFilter)."""

    def test_navbar_cliente_resalta_seccion_y_no_muestra_links_staff(self):
        self.client.force_login(self.u1, backend="accounts.backends.UsuarioBackend")

        citas_respuesta = self.client.get("/cliente/citas")
        self.assertContains(citas_respuesta, 'href="/cliente/citas" aria-current="page"')
        self.assertNotContains(citas_respuesta, 'href="/admin/citas"')
        self.assertNotContains(citas_respuesta, 'href="/inventario"')

        historial_respuesta = self.client.get("/cliente/historial-citas")
        self.assertContains(historial_respuesta, 'href="/cliente/historial-citas" aria-current="page"')

    def test_crud_cita_desde_formularios(self):
        self.client.force_login(self.admin, backend="accounts.backends.UsuarioBackend")
        entrada = manana(10).strftime("%Y-%m-%dT%H:%M")
        self.client.post("/admin/citas", {"fechaEntrada": entrada, "idservicio": self.servicio.pk, "idcliente": self.c1.pk,
                                          "iddoctor": self.doctor.pk, "estado": "PENDIENTE"})
        cita = Cita.objects.get()
        self.assertEqual(self.client.get(f"/admin/citas/{cita.pk}/editar").status_code, 200)
        self.client.post(f"/admin/citas/{cita.pk}", {"_method": "put", "fechaEntrada": entrada, "idservicio": self.servicio.pk,
                                                     "idcliente": self.c1.pk, "iddoctor": self.doctor.pk, "estado": "CONFIRMADA"})
        self.assertEqual(Cita.objects.get().estado, "CONFIRMADA")
        self.assertEqual(self.client.get(f"/admin/citas/{cita.pk}/pdf")["Content-Type"], "application/pdf")
        self.assertIn("spreadsheetml", self.client.get(f"/admin/citas/{cita.pk}/excel")["Content-Type"])
        self.client.post(f"/admin/citas/{cita.pk}", {"_method": "delete"})
        self.assertEqual(Cita.objects.count(), 0)

    def test_eliminar_cita_desde_historial(self):
        self.client.force_login(self.admin, backend="accounts.backends.UsuarioBackend")
        cita = Cita.objects.create(
            fecha_entrada=manana(10),
            fecha_salida=manana(11),
            estado=EstadoCita.ATENDIDA,
            cliente=self.c1,
            servicio=self.servicio,
            doctor=self.doctor,
        )

        respuesta = self.client.post(f"/admin/historial-citas/{cita.pk}", {"_method": "delete"})

        self.assertRedirects(respuesta, "/admin/historial-citas")
        self.assertFalse(Cita.objects.filter(pk=cita.pk).exists())

    def test_put_y_delete_con_csrf_del_formulario(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.admin, backend="accounts.backends.UsuarioBackend")
        pagina = cliente.get("/servicios")
        token = pagina.cookies["csrftoken"].value
        alta = cliente.post("/servicios", {"csrfmiddlewaretoken": token, "nombre": "Ortodoncia", "costo": "50000"})
        self.assertEqual(alta.status_code, 302)
        servicio = Servicio.objects.get(nombre="Ortodoncia")
        edicion = cliente.post(
            f"/servicios/{servicio.pk}",
            {"csrfmiddlewaretoken": token, "_method": "put", "nombre": "Ortodoncia plus", "costo": "60000"},
        )
        self.assertEqual(edicion.status_code, 302)
        servicio.refresh_from_db()
        self.assertEqual(servicio.nombre, "Ortodoncia plus")
        baja = cliente.post(f"/servicios/{servicio.pk}", {"csrfmiddlewaretoken": token, "_method": "delete"})
        self.assertEqual(baja.status_code, 302)
        self.assertFalse(Servicio.objects.filter(pk=servicio.pk).exists())

    def test_reportes(self):
        self.client.force_login(self.admin, backend="accounts.backends.UsuarioBackend")
        citas.agendar(manana(10), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)
        for ruta in ("/admin/citas/reporte/pdf", "/admin/citas/reporte/excel", "/admin/usuarios/reporte/pdf", "/servicios/reporte/excel",
                     "/inventario/reporte/pdf", "/admin/proveedores/reporte/excel", "/admin/historial-citas/reporte/pdf"):
            r = self.client.get(ruta)
            self.assertEqual(r.status_code, 200, ruta)
            self.assertGreater(len(r.content), 500, ruta)

    def test_dashboard(self):
        c = citas.agendar(manana(10), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)
        Cita.objects.filter(pk=c.pk).update(estado="ATENDIDA")
        self.client.force_login(self.emp, backend="accounts.backends.UsuarioBackend")
        r = self.client.get(f"/empleado/dashboard?anio={c.fecha_entrada.year}")
        self.assertEqual((r.context["stats"].total_citas, r.context["stats"].ingresos), (1, Decimal("120000")))
        self.assertContains(self.client.get("/empleado/dashboard?anio=2020"), "no puede ser anterior")

    def test_reportes_dashboard(self):
        self.client.force_login(self.admin, backend="accounts.backends.UsuarioBackend")
        cita = citas.agendar(manana(10), self.servicio.pk, self.c1.pk, id_doctor=self.doctor.pk)
        Cita.objects.filter(pk=cita.pk).update(estado=EstadoCita.ATENDIDA)
        ruta = f"/admin/dashboard/reporte/"
        r = self.client.get(f"{ruta}pdf?anio={cita.fecha_entrada.year}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        r = self.client.get(f"{ruta}excel?anio={cita.fecha_entrada.year}")
        self.assertEqual(r.status_code, 200)
        self.assertIn("spreadsheetml", r["Content-Type"])
        hoja = load_workbook(BytesIO(r.content), data_only=False).active
        self.assertTrue(hoja.sheet_view.showGridLines)
        self.assertEqual(hoja["A7"].value, "Métrica")
        self.assertIsNone(hoja["C7"].fill.fill_type)
        fila_cita = next(f for f in range(1, hoja.max_row + 1) if hoja.cell(f, 1).value == cita.pk)
        self.assertEqual(hoja.cell(fila_cita, 3).value, self.u1.name)
        self.assertEqual(hoja.cell(fila_cita, 4).value, self.servicio.nombre)
        self.assertEqual(hoja.cell(fila_cita, 5).value, self.servicio.costo)
        self.assertTrue(str(hoja.cell(fila_cita + 1, 5).value).startswith("=SUM("))

    def test_paginas_publicas(self):
        for ruta in ("/", "/mision", "/vision", "/objetivos", "/servicios-publicos", "/login", "/register"):
            self.assertEqual(self.client.get(ruta).status_code, 200, ruta)
        self.assertEqual(self.client.get("/servicios/publicos").status_code, 302)


class Inventarios(Base):
    def test_validaciones_y_stock(self):
        with self.assertRaisesMessage(BusinessError, "nombre"):
            inv.crear("", 1, Decimal(1), None, None, None)
        with self.assertRaisesMessage(BusinessError, "negativo"):
            inv.crear("X", -1, Decimal(1), None, None, None)
        with self.assertRaisesMessage(BusinessError, "mayor que cero"):
            inv.crear("X", 1, Decimal(0), None, None, None)
        item = inv.crear("Guantes", 10, Decimal(35000), "Dental Andes", None, None)
        inv.descontar_stock(item.pk, 4)
        self.assertEqual(Inventario.objects.get(pk=item.pk).stock, 6)
        with self.assertRaisesMessage(BusinessError, "No hay suficiente stock de Guantes. Stock disponible: 6"):
            inv.descontar_stock(item.pk, 7)
        inv.aumentar_stock(item.pk, 4)
        self.assertEqual(Inventario.objects.get(pk=item.pk).stock, 10)

    def test_toggle_y_filtros(self):
        a = inv.crear("A", 5, Decimal(10), "P1", None, None)
        inv.crear("B", 50, Decimal(10), "P2", None, None)
        inv.toggle_estado(a.pk)
        self.assertEqual([i.nombre for i in inv.buscar_con_filtros(estado="INACTIVO")], ["A"])
        self.assertEqual([i.nombre for i in inv.buscar_con_filtros(stock_min=10)], ["B"])
        with self.assertRaisesMessage(BusinessError, "mínimo"):
            inv.buscar_con_filtros(stock_min=10, stock_max=1)
        with self.assertRaises(BusinessError):
            inv.validar_disponible_para_venta(Inventario.objects.get(pk=a.pk))

    def test_proveedor_duplicado(self):
        inv.crear_proveedor({"nombre": "Dental Andes"})
        with self.assertRaisesMessage(BusinessError, "Ya existe un proveedor"):
            inv.crear_proveedor({"nombre": "dental andes"})

    def test_imagen_url(self):
        i = Inventario(nombre="x", stock=1, imagen=None, ultima_actualizacion=datetime(2026, 1, 1))
        self.assertTrue(i.imagen_url.startswith("/static/img/producto-default.svg?v=") or i.imagen_url.startswith("/static/img/producto-default.svg"))
        i.imagen = "/uploads/productos/a b.png"
        self.assertTrue(i.imagen_url.startswith("/uploads/productos/a b.png?v="))
        i.imagen = "static/img/Guantes de latex.png"
        self.assertIn("/static/img/Guantes%20de%20latex.png?v=", i.imagen_url)

    def test_subida_imagen_validada(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        with self.assertRaisesMessage(BusinessError, "JPG, JPEG, PNG o WEBP"):
            inv.guardar_imagen(SimpleUploadedFile("a.gif", b"x", content_type="image/gif"))
        with self.assertRaisesMessage(BusinessError, "no es válido"):
            inv.guardar_imagen(SimpleUploadedFile("a.png", b"x", content_type="text/html"))
