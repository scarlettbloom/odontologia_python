from django.test import TestCase
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from accounts.models import Cliente, Rol, Usuario
from citas.models import Cita, Doctor
from servicios.models import Servicio

from .models import Conversacion
from .services import procesar_local


class FlujoDoctoresChatbotTests(TestCase):
    def setUp(self):
        self.usuario = Usuario.objects.create_user(
            "paciente-chat@example.com", "Clave*123", name="Paciente", rol=Rol.CLIENTE,
        )
        Cliente.objects.create(usuario=self.usuario)
        self.servicio = Servicio.objects.create(nombre="Limpieza", costo=Decimal("120000"))
        self.doctor = Doctor.objects.create(
            nombre="Ana", apellido="Pérez", email="ana-chat@example.com",
        )
        self.doctor.servicios.add(self.servicio)
        self.conv = Conversacion.objects.create(usuario=self.usuario)

    def test_chatbot_lista_doctores_y_agenda_con_doctor(self):
        respuesta = procesar_local(self.usuario, self.conv, "Ver doctores y los servicios que atienden")
        self.assertIn("Dr. Ana Pérez", respuesta)
        self.assertIn("Limpieza", respuesta)

        respuesta = procesar_local(self.usuario, self.conv, "Quiero agendar una cita")
        self.assertIn("Limpieza", respuesta)
        respuesta = procesar_local(self.usuario, self.conv, "Limpieza")
        self.assertIn("Dr. Ana Pérez", respuesta)
        respuesta = procesar_local(self.usuario, self.conv, "1")
        self.assertIn("Dr. Ana Pérez", respuesta)

        proxima_fecha = timezone.now().date() + timedelta(days=1)
        while proxima_fecha.weekday() >= 5:
            proxima_fecha += timedelta(days=1)
        dias = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
        respuesta = procesar_local(self.usuario, self.conv, f"{dias[proxima_fecha.weekday()]} a las 10 AM")
        self.assertIn("¿Confirmas", respuesta)
        self.assertIn("Dr. Ana Pérez", respuesta)

        respuesta = procesar_local(self.usuario, self.conv, "sí")
        cita = Cita.objects.get(cliente__usuario=self.usuario)
        self.assertEqual(cita.doctor_id, self.doctor.pk)
        self.assertIn("Dr. Ana Pérez", respuesta)

# Create your tests here.
