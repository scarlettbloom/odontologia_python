import re
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core import mail
from django.test import RequestFactory, TestCase
from django.utils import timezone

from accounts.models import Cliente, Rol, Usuario
from citas import services
from citas.models import Cita, Doctor, EstadoCita
from core.exceptions import BusinessError
from servicios.models import Servicio


def fecha_proxima_con_dia_semana(dia_semana):
    hoy = timezone.now().date()
    dias_hasta = (dia_semana - hoy.weekday()) % 7 or 7
    return hoy + timedelta(days=dias_hasta)


class ReglasHorarioCitasTests(TestCase):
    def validar_hora(self, fecha, hora):
        entrada = datetime.combine(fecha, time(hour=hora))
        services.validar_reglas_agenda(entrada, entrada + timedelta(hours=1))

    def validar_media_hora(self, fecha, hora, minuto=30):
        entrada = datetime.combine(fecha, time(hour=hora, minute=minuto))
        services.validar_reglas_agenda(entrada, entrada + timedelta(hours=1))

    def test_lunes_a_viernes_permite_de_ocho_a_seis_y_rechaza_fuera_del_horario(self):
        for dia_semana in range(5):
            fecha = fecha_proxima_con_dia_semana(dia_semana)
            self.validar_hora(fecha, 8)
            self.validar_hora(fecha, 18)
            with self.assertRaisesMessage(BusinessError, "hora exacta"):
                self.validar_media_hora(fecha, 8)
            with self.assertRaisesMessage(BusinessError, "horario laboral"):
                self.validar_hora(fecha, 7)
            with self.assertRaisesMessage(BusinessError, "finaliza a las 7:00 PM"):
                self.validar_hora(fecha, 19)

    def test_sabado_permite_hasta_las_dos_y_cierra_a_las_tres(self):
        sabado = fecha_proxima_con_dia_semana(5)

        self.validar_hora(sabado, 9)
        self.validar_hora(sabado, 14)
        with self.assertRaisesMessage(BusinessError, "hora exacta"):
            self.validar_media_hora(sabado, 9)
        with self.assertRaisesMessage(BusinessError, "finaliza a las 3:00 PM"):
            self.validar_hora(sabado, 15)

    def test_rechaza_inicio_en_minutos_distintos_de_cero(self):
        fecha = fecha_proxima_con_dia_semana(0)
        entrada = datetime.combine(fecha, time(hour=8, minute=15))

        with self.assertRaisesMessage(BusinessError, "hora exacta"):
            services.validar_reglas_agenda(entrada, entrada + timedelta(hours=1))

    def test_domingo_no_permite_agendar(self):
        domingo = fecha_proxima_con_dia_semana(6)

        with self.assertRaisesMessage(BusinessError, "No se pueden agendar citas los domingos"):
            self.validar_hora(domingo, 9)

    def test_agendamiento_acepta_el_ultimo_bloque_del_sabado_y_rechaza_domingo(self):
        servicio = Servicio.objects.create(nombre="Limpieza", costo=Decimal("120000"))
        usuario = Usuario.objects.create_user(
            "cliente@example.com",
            "Clave*123",
            name="Cliente",
            rol=Rol.CLIENTE,
        )
        cliente = Cliente.objects.create(usuario=usuario)
        doctor = Doctor.objects.create(nombre="Ana", apellido="Doctora", email="doctora@example.com")

        sabado = fecha_proxima_con_dia_semana(5)
        entrada_sabado = datetime.combine(sabado, time(14))
        services.agendar(entrada_sabado, servicio.pk, cliente.pk, id_doctor=doctor.pk)
        cita = Cita.objects.get(fecha_entrada=entrada_sabado)
        self.assertEqual(cita.fecha_salida, datetime.combine(sabado, time(15)))

        domingo = fecha_proxima_con_dia_semana(6)
        with self.assertRaisesMessage(BusinessError, "No se pueden agendar citas los domingos"):
            services.agendar(datetime.combine(domingo, time(9)), servicio.pk, cliente.pk, id_doctor=doctor.pk)


class CalendarioHorarioCitasTests(TestCase):
    def setUp(self):
        self.admin = Usuario.objects.create_user(
            "agenda@example.com",
            "Clave*123",
            name="Administrador",
            rol=Rol.ADMINISTRADOR,
        )
        self.client.force_login(self.admin, backend="accounts.backends.UsuarioBackend")

    def consultar_dia(self, fecha):
        return self.client.get(
            f"/admin/citas/calendario?mes={fecha:%Y-%m}&dia={fecha:%Y-%m-%d}"
        )

    def test_calendario_muestra_horario_sabado_y_domingo_cerrado(self):
        sabado = fecha_proxima_con_dia_semana(5)
        respuesta_sabado = self.consultar_dia(sabado)

        self.assertEqual(respuesta_sabado.status_code, 200)
        self.assertEqual(len(respuesta_sabado.context["citas_libres"]), 6)
        self.assertEqual(respuesta_sabado.context["citas_libres"][0]["inicio"], "9:00 AM")
        self.assertEqual(respuesta_sabado.context["citas_libres"][-1]["inicio"], "2:00 PM")
        self.assertFalse(respuesta_sabado.context["dia_cerrado"])

        domingo = fecha_proxima_con_dia_semana(6)
        respuesta_domingo = self.consultar_dia(domingo)

        self.assertEqual(respuesta_domingo.status_code, 200)
        self.assertEqual(respuesta_domingo.context["citas_libres"], [])
        self.assertTrue(respuesta_domingo.context["dia_cerrado"])
        self.assertContains(respuesta_domingo, "La clínica permanece cerrada")

    def test_calendario_muestra_horario_lunes_a_viernes(self):
        lunes = fecha_proxima_con_dia_semana(0)
        respuesta = self.consultar_dia(lunes)

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(len(respuesta.context["citas_libres"]), 11)
        self.assertEqual(respuesta.context["citas_libres"][0]["inicio"], "8:00 AM")
        self.assertEqual(respuesta.context["citas_libres"][-1]["inicio"], "6:00 PM")
        self.assertFalse(respuesta.context["dia_cerrado"])

    def test_selectores_de_hora_muestran_solo_horas_en_punto(self):
        respuesta_admin = self.client.get("/admin/citas")
        self.assertEqual(respuesta_admin.status_code, 200)
        self.assertEqual(respuesta_admin.content.decode().count('data-cita-fecha-hora'), 1)
        self.assertContains(respuesta_admin, 'data-cita-hora required disabled')
        self.assertNotContains(respuesta_admin, "El selector avanza cada 30 minutos")

        servicio = Servicio.objects.create(nombre="Limpieza", costo=Decimal("120000"))
        doctor = Doctor.objects.create(nombre="Ana", apellido="Doctora", email="doctora@example.com")

        usuario_cliente = Usuario.objects.create_user(
            "cliente@example.com",
            "Clave*123",
            name="Cliente",
            rol=Rol.CLIENTE,
        )
        cliente = Cliente.objects.create(usuario=usuario_cliente)
        fecha_entrada = datetime.combine(fecha_proxima_con_dia_semana(0), time(10))
        cita = Cita.objects.create(
            fecha_entrada=fecha_entrada,
            fecha_salida=fecha_entrada + timedelta(hours=1),
            estado=EstadoCita.PENDIENTE,
            cliente=cliente,
            servicio=servicio,
            doctor=doctor,
        )

        respuesta_editar_admin = self.client.get(f"/admin/citas/{cita.pk}/editar")
        self.assertEqual(respuesta_editar_admin.content.decode().count('data-cita-fecha-hora'), 2)
        self.assertContains(respuesta_editar_admin, 'data-cita-cerrado hidden')
        self.assertIn(
            f'value="{fecha_entrada:%Y-%m-%dT%H:%M}" data-cita-fecha-hora',
            respuesta_editar_admin.content.decode(),
        )

        self.client.force_login(usuario_cliente, backend="accounts.backends.UsuarioBackend")
        respuesta_cliente = self.client.get("/cliente/citas")
        self.assertEqual(respuesta_cliente.status_code, 200)
        self.assertContains(
            respuesta_cliente,
            "Horario: lunes a viernes, 8:00 a. m. a 7:00 p. m.; sábados, "
            "9:00 a. m. a 3:00 p. m.; domingos cerrado. La cita debe iniciar "
            "en punto (:00) y dura una hora.",
        )
        self.assertEqual(respuesta_cliente.content.decode().count('data-cita-fecha-hora'), 1)
        self.assertContains(respuesta_cliente, 'data-cita-hora required disabled')
        self.assertNotContains(respuesta_cliente, "El selector avanza cada 30 minutos")

        respuesta_editar_cliente = self.client.get(f"/cliente/citas/{cita.pk}/editar")
        self.assertEqual(respuesta_editar_cliente.content.decode().count('data-cita-fecha-hora'), 2)
        self.assertContains(respuesta_editar_cliente, 'data-cita-cerrado hidden')
        self.assertIn(
            f'value="{fecha_entrada:%Y-%m-%dT%H:%M}" data-cita-fecha-hora',
            respuesta_editar_cliente.content.decode(),
        )


class VerificacionDoctorTests(TestCase):
    def test_cambiar_correo_doctor_reinicia_verificacion_y_bienvenida(self):
        doctor = Doctor.objects.create(
            nombre="Ana",
            apellido="Doctora",
            email="ana.antigua@example.com",
            email_verificado=True,
            bienvenida_enviada=True,
        )

        services.actualizar_doctor(
            doctor.pk,
            "Ana",
            "Doctora",
            "ana.nueva@example.com",
        )

        doctor.refresh_from_db()
        self.assertFalse(doctor.email_verificado)
        self.assertFalse(doctor.bienvenida_enviada)

    def test_verificar_correo_envia_bienvenida_sin_credenciales(self):
        request = RequestFactory().get("/")
        doctor = services.crear_doctor("Ana", "Doctora", "ana.doctora@example.com")
        self.assertTrue(services.reenviar_verificacion_doctor(doctor.pk, request))

        self.assertFalse(doctor.email_verificado)
        self.assertEqual(len(mail.outbox), 1)
        contenido_verificacion = mail.outbox[0].alternatives[0][0]
        coincidencia = re.search(r"/doctor/verificar-email/([^\"<\s]+)", contenido_verificacion)
        self.assertIsNotNone(coincidencia)

        url_verificacion = f"/doctor/verificar-email/{coincidencia.group(1)}"
        confirmacion = self.client.get(url_verificacion)
        self.assertEqual(confirmacion.status_code, 200)
        doctor.refresh_from_db()
        self.assertFalse(doctor.email_verificado)
        respuesta = self.client.post(url_verificacion)

        self.assertEqual(respuesta.status_code, 200)
        doctor.refresh_from_db()
        self.assertTrue(doctor.email_verificado)
        self.assertTrue(doctor.bienvenida_enviada)
        self.assertEqual(len(mail.outbox), 2)
        bienvenida = mail.outbox[1].alternatives[0][0]
        self.assertIn("Doctores", bienvenida)
        self.assertNotIn("Contraseña", bienvenida)
