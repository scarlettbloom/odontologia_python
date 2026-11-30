from django.test import SimpleTestCase, TestCase

from accounts.models import Rol, Usuario
from core.exceptions import BusinessError

from .models import EstadoInventario, Inventario
from .services import UMBRAL_STOCK_BAJO, buscar_stock_bajo
from .views import _campos


class CamposInventarioTests(SimpleTestCase):
    def test_acepta_letras_acentuadas_y_valores_numericos(self):
        campos = _campos({
            "nombre": "Guantes estériles",
            "nombreProveedor": "Clínica Dental",
            "stock": "12",
            "precioUnitario": "25.50",
        })

        self.assertEqual(campos["nombre"], "Guantes estériles")
        self.assertEqual(campos["nombre_proveedor"], "Clínica Dental")
        self.assertEqual(campos["stock"], 12)
        self.assertEqual(str(campos["precio"]), "25.50")

    def test_rechaza_caracteres_no_letras_en_producto_y_proveedor(self):
        for campo, valor in (("nombre", "Guantes 2"), ("nombreProveedor", "Proveedor 2")):
            datos = {"nombre": "Guantes", "nombreProveedor": "Proveedor", "stock": "1", "precioUnitario": "1"}
            datos[campo] = valor
            with self.subTest(campo=campo), self.assertRaises(BusinessError):
                _campos(datos)

    def test_rechaza_stock_no_entero(self):
        for stock in ("1.5", "1e2", "-1"):
            with self.subTest(stock=stock), self.assertRaises(BusinessError):
                _campos({"nombre": "Guantes", "stock": stock, "precioUnitario": "1"})

    def test_rechaza_precio_con_letras_o_formato_no_permitido(self):
        for precio in ("1e2", "abc", "-1"):
            with self.subTest(precio=precio), self.assertRaises(BusinessError):
                _campos({"nombre": "Guantes", "stock": "1", "precioUnitario": precio})


class AlertasStockBajoTests(TestCase):
    def test_busca_productos_activos_hasta_el_umbral_incluyendo_agotados(self):
        Inventario.objects.create(nombre="Límite", stock=UMBRAL_STOCK_BAJO, estado=EstadoInventario.ACTIVO)
        Inventario.objects.create(nombre="Agotado", stock=0, estado=EstadoInventario.ACTIVO)
        Inventario.objects.create(nombre="Disponible", stock=UMBRAL_STOCK_BAJO + 1, estado=EstadoInventario.ACTIVO)
        Inventario.objects.create(nombre="Inactivo", stock=1, estado=EstadoInventario.INACTIVO)

        self.assertEqual(list(buscar_stock_bajo().values_list("nombre", flat=True)), ["Agotado", "Límite"])

    def test_inventario_muestra_alerta_a_personal(self):
        Inventario.objects.create(nombre="Guantes", stock=2, estado=EstadoInventario.ACTIVO)
        empleado = Usuario.objects.create_user(
            "empleado@ejemplo.com", "Clave123!segura", name="Empleado", rol=Rol.EMPLEADO
        )
        self.client.force_login(empleado, backend="accounts.backends.UsuarioBackend")

        respuesta = self.client.get("/inventario")

        self.assertContains(respuesta, "Alerta de bajo stock")
        self.assertContains(respuesta, "Guantes")
        self.assertContains(respuesta, "2 unidades")
