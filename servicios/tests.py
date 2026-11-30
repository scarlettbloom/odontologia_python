from django.test import TestCase

from accounts.models import Rol, Usuario
from core.exceptions import BusinessError

from .models import Servicio
from .views import _datos


class DatosServicioTests(TestCase):
    def test_acepta_nombre_con_letras_acentuadas_y_costo_decimal(self):
        datos = _datos({"nombre": "Limpieza estética", "descripcion": "Consulta", "costo": "125.50"})

        self.assertEqual(datos["nombre"], "Limpieza estética")
        self.assertEqual(str(datos["costo"]), "125.50")

    def test_rechaza_nombre_con_numeros_o_signos(self):
        for nombre in ("Limpieza 2", "Limpieza-dental"):
            with self.subTest(nombre=nombre), self.assertRaises(BusinessError):
                _datos({"nombre": nombre, "costo": "100"})

    def test_rechaza_costo_no_numerico_o_no_finito(self):
        for costo in ("abc", "NaN", "Infinity", "1e2", "1E2", "-1"):
            with self.subTest(costo=costo), self.assertRaises(BusinessError):
                _datos({"nombre": "Limpieza dental", "costo": costo})

    def test_rechaza_costo_cero_con_error_claro(self):
        with self.assertRaisesMessage(BusinessError, "El precio del servicio debe ser mayor que cero."):
            _datos({"nombre": "Limpieza dental", "costo": "0"})


class ConsultaServiciosTests(TestCase):
    def setUp(self):
        self.servicio = Servicio.objects.create(
            nombre="Limpieza dental", descripcion="Limpieza completa y revisión.", costo="125.50"
        )
        self.cliente = Usuario.objects.create_user(
            "cliente@ejemplo.com", "Clave123!segura", name="Cliente", rol=Rol.CLIENTE
        )
        self.client.force_login(self.cliente, backend="accounts.backends.UsuarioBackend")

    def test_cliente_consulta_catalogo_y_detalle_completo(self):
        listado = self.client.get("/servicios/publicos")
        detalle = self.client.get(f"/servicios/publicos/{self.servicio.pk}")

        self.assertEqual(listado.status_code, 200)
        self.assertContains(listado, "Limpieza dental")
        self.assertContains(listado, "Ver detalle completo")
        self.assertContains(listado, 'href="/servicios/publicos" aria-current="page">Servicios</a>')
        self.assertEqual(detalle.status_code, 200)
        self.assertContains(detalle, "Limpieza completa y revisión.")
        self.assertContains(detalle, "$ 125,50")

    def test_catalogo_dinamico_requiere_sesion_y_pagina_publica_conserva_carrusel(self):
        self.client.logout()

        for ruta in ("/servicios/publicos", f"/servicios/publicos/{self.servicio.pk}"):
            with self.subTest(ruta=ruta):
                respuesta = self.client.get(ruta)
                self.assertEqual(respuesta.status_code, 302)
                self.assertIn("/login?next=", respuesta["Location"])

        pagina_publica = self.client.get("/servicios-publicos")
        self.assertEqual(pagina_publica.status_code, 200)
        self.assertEqual(pagina_publica.content.count(b"<nav "), 1)
        self.assertContains(pagina_publica, "NUESTROS SERVICIOS")
        self.assertContains(pagina_publica, "servicio1.jpg")
        self.assertNotContains(pagina_publica, "Ver detalle completo")

    def test_cliente_no_puede_crear_editar_ni_eliminar_servicios(self):
        crear = self.client.post("/servicios", {"nombre": "Ortodoncia", "costo": "500"})
        editar = self.client.post(
            f"/servicios/{self.servicio.pk}",
            {"_method": "put", "nombre": "Nuevo nombre", "costo": "200"},
        )
        eliminar = self.client.post(f"/servicios/{self.servicio.pk}", {"_method": "delete"})

        self.assertEqual((crear.status_code, editar.status_code, eliminar.status_code), (403, 403, 403))
        self.assertFalse(Servicio.objects.filter(nombre="Ortodoncia").exists())
        self.servicio.refresh_from_db()
        self.assertEqual(self.servicio.nombre, "Limpieza dental")

    def test_error_de_precio_cero_se_muestra_al_regresar_al_formulario(self):
        administrador = Usuario.objects.create_user(
            "admin@ejemplo.com", "Clave123!segura", name="Admin", rol=Rol.ADMINISTRADOR
        )
        self.client.force_login(administrador, backend="accounts.backends.UsuarioBackend")

        respuesta = self.client.post("/servicios", {"nombre": "Consulta", "costo": "0"}, follow=True)

        self.assertContains(respuesta, "El precio del servicio debe ser mayor que cero.")
        self.assertFalse(Servicio.objects.filter(nombre="Consulta").exists())
