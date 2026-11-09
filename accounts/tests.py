from django.test import TestCase

from core.exceptions import BusinessError

from .forms import PerfilForm
from .models import EstadoUsuario, Rol, Usuario
from .services import actualizar_perfil, desactivar_cuenta, reactivar_cuenta


class PerfilTests(TestCase):
    def crear_usuario(self, rol=Rol.CLIENTE):
        usuario = Usuario(
            name="Nombre completo",
            email=f"{rol}@example.com",
            rol=rol,
            telefono="3001234567",
        )
        usuario.set_password("Clave123!segura")
        usuario.save()
        return usuario

    def test_perfil_guarda_apellido_y_conserva_nombre_completo(self):
        usuario = self.crear_usuario()
        form = PerfilForm(
            {
                "nombre": "Nombre",
                "apellido": "Apellido",
                "email": usuario.email,
                "telefono": "3001234567",
                "password_actual": "",
                "nueva_password": "",
                "confirmar_password": "",
            },
            user=usuario,
        )

        self.assertEqual(form.initial["nombre"], "Nombre completo")
        self.assertEqual(form.initial["apellido"], "")
        self.assertTrue(form.is_valid(), form.errors)
        actualizar_perfil(
            usuario,
            nombre=form.cleaned_data["nombre"],
            apellido=form.cleaned_data["apellido"],
            email=form.cleaned_data["email"],
            telefono=form.cleaned_data["telefono"],
        )

        usuario.refresh_from_db()
        self.assertEqual(usuario.name, "Nombre Apellido")
        self.assertEqual(usuario.apellido, "Apellido")

    def test_cambiar_contrasena_requiere_contrasena_actual(self):
        usuario = self.crear_usuario()
        form = PerfilForm(
            {
                "nombre": "Nombre",
                "apellido": "",
                "email": usuario.email,
                "telefono": "3001234567",
                "password_actual": "incorrecta",
                "nueva_password": "Nueva123!clave",
                "confirmar_password": "Nueva123!clave",
            },
            user=usuario,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("password_actual", form.errors)

    def test_perfil_rechaza_numeros_en_nombre_y_apellido(self):
        usuario = self.crear_usuario()
        for campo, valor in (("nombre", "Nombre2"), ("apellido", "Apellido3")):
            datos = {
                "nombre": "Nombre",
                "apellido": "Apellido",
                "email": usuario.email,
                "telefono": "3001234567",
                "password_actual": "",
                "nueva_password": "",
                "confirmar_password": "",
            }
            datos[campo] = valor
            with self.subTest(campo=campo):
                form = PerfilForm(datos, user=usuario)
                self.assertFalse(form.is_valid())
                self.assertIn(campo, form.errors)

    def test_perfil_rechaza_letras_en_celular(self):
        usuario = self.crear_usuario()
        form = PerfilForm(
            {
                "nombre": "Nombre",
                "apellido": "",
                "email": usuario.email,
                "telefono": "30012abc67",
                "password_actual": "",
                "nueva_password": "",
                "confirmar_password": "",
            },
            user=usuario,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("telefono", form.errors)

    def test_desactivar_y_reactivar_conserva_la_cuenta(self):
        usuario = self.crear_usuario()

        desactivar_cuenta(usuario)
        usuario.refresh_from_db()
        self.assertEqual(usuario.estado, EstadoUsuario.INACTIVO)
        self.assertTrue(usuario.desactivada_por_usuario)
        self.assertTrue(Usuario.objects.filter(pk=usuario.pk).exists())

        reactivar_cuenta(usuario)
        usuario.refresh_from_db()
        self.assertEqual(usuario.estado, EstadoUsuario.ACTIVO)
        self.assertFalse(usuario.desactivada_por_usuario)

    def test_no_permite_desactivar_al_unico_administrador(self):
        usuario = self.crear_usuario(Rol.ADMINISTRADOR)

        with self.assertRaisesMessage(BusinessError, "único administrador activo"):
            desactivar_cuenta(usuario)

        usuario.refresh_from_db()
        self.assertEqual(usuario.estado, EstadoUsuario.ACTIVO)

    def test_iniciar_sesion_reactiva_cuenta_desactivada_por_el_usuario(self):
        usuario = self.crear_usuario()
        desactivar_cuenta(usuario)

        respuesta = self.client.post(
            "/login", {"email": usuario.email, "password": "Clave123!segura"}
        )

        usuario.refresh_from_db()
        self.assertEqual(respuesta.status_code, 302)
        self.assertTrue(usuario.is_active)
        self.assertFalse(usuario.desactivada_por_usuario)

    def test_cliente_empleado_y_administrador_pueden_abrir_el_perfil(self):
        for rol in (Rol.CLIENTE, Rol.EMPLEADO, Rol.ADMINISTRADOR):
            with self.subTest(rol=rol):
                usuario = self.crear_usuario(rol)
                self.client.force_login(usuario)

                respuesta = self.client.get("/perfil")

                self.assertEqual(respuesta.status_code, 200)
                self.assertContains(respuesta, "Editar perfil")
                self.assertContains(respuesta, 'name="apellido"')
                self.client.logout()

    def test_desactivar_perfil_cierra_sesion_y_conserva_usuario(self):
        usuario = self.crear_usuario()
        self.client.force_login(usuario)

        respuesta = self.client.post("/perfil/desactivar", {"confirmacion": "DESACTIVAR"})

        usuario.refresh_from_db()
        self.assertRedirects(respuesta, "/login", fetch_redirect_response=False)
        self.assertEqual(usuario.estado, EstadoUsuario.INACTIVO)
        self.assertTrue(Usuario.objects.filter(pk=usuario.pk).exists())
        self.assertFalse("_auth_user_id" in self.client.session)
