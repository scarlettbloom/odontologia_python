from django.test import TestCase

from core.exceptions import BusinessError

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
