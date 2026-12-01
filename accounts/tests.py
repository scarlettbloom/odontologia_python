from unittest import skipUnless

from django.db import IntegrityError, connection, transaction
from django.core import mail
from django.test import TestCase

from allauth.account.models import EmailAddress
from core.exceptions import BusinessError

from .forms import PerfilForm
from .models import EstadoUsuario, Rol, Usuario
from .services import actualizar, actualizar_perfil, crear, desactivar_cuenta, reactivar_cuenta


class RegistroTests(TestCase):
    def test_registro_normal_guarda_telefono_y_correo_allauth(self):
        telefono = "3161234567"
        respuesta = self.client.post(
            "/register",
            {
                "nombre": "Laura",
                "apellido": "Gomez",
                "email": "laura.registro@example.com",
                "telefono": telefono,
                "password": "Clave123!segura",
            },
        )

        self.assertEqual(respuesta.status_code, 200)
        usuario = Usuario.objects.get(email="laura.registro@example.com")
        self.assertEqual(usuario.telefono, telefono)
        correo = EmailAddress.objects.get(user=usuario, email=usuario.email)
        self.assertTrue(correo.primary)
        self.assertFalse(correo.verified)

    def test_alta_desde_usuarios_admin_guarda_correo_allauth(self):
        administrador = Usuario.objects.create_user(
            "admin.registro@example.com",
            "Clave123!segura",
            name="Admin",
            rol=Rol.ADMINISTRADOR,
        )
        self.client.force_login(administrador)
        telefono = "3171234567"

        respuesta = self.client.post(
            "/admin/usuarios",
            {
                "name": "Cliente Nuevo",
                "email": "cliente.nuevo@example.com",
                "telefono": telefono,
                "rol": Rol.CLIENTE,
                "password": "Clave123!segura",
            },
        )

        self.assertRedirects(respuesta, "/admin/usuarios", fetch_redirect_response=False)
        usuario = Usuario.objects.get(email="cliente.nuevo@example.com")
        self.assertEqual(usuario.telefono, telefono)
        correo = EmailAddress.objects.get(user=usuario, email=usuario.email)
        self.assertTrue(correo.primary)
        self.assertFalse(correo.verified)


@skipUnless(connection.vendor == "mysql", "MySQL-specific generated-column indexes")
class EmailAddressConstraintTests(TestCase):
    def test_mysql_indexes_enforce_emailaddress_constraints(self):
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(cursor, EmailAddress._meta.db_table)

        self.assertTrue(constraints["unique_primary_email_mysql"]["unique"])
        self.assertTrue(constraints["unique_verified_email_mysql"]["unique"])

        usuario = Usuario.objects.create_user("principal@example.com", "Clave123!", name="Principal")
        otro_usuario = Usuario.objects.create_user("otro@example.com", "Clave123!", name="Otro")
        EmailAddress.objects.create(
            user=usuario,
            email="principal@example.com",
            primary=True,
            verified=True,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                EmailAddress.objects.create(
                    user=usuario,
                    email="secundario@example.com",
                    primary=True,
                    verified=False,
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                EmailAddress.objects.create(
                    user=otro_usuario,
                    email="principal@example.com",
                    primary=False,
                    verified=True,
                )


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

    def test_pagina_de_inicio_de_sesion_se_renderiza(self):
        respuesta = self.client.get("/login")

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Iniciar Sesión")
        self.assertContains(respuesta, "wilsonmontenegroodontologia@gmail.com")
        self.assertNotContains(respuesta, "{{ CONTACTO.email }}")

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

    def test_crear_usuario_envia_bienvenida_segun_rol(self):
        for rol in (Rol.EMPLEADO, Rol.ADMINISTRADOR, Rol.CLIENTE):
            with self.subTest(rol=rol):
                mail.outbox.clear()
                email = f"{rol}@example.com"
                with self.captureOnCommitCallbacks(execute=True):
                    crear("Nombre Nuevo", email, "3001234567", rol, "Clave123!segura")

                self.assertEqual(len(mail.outbox), 1)
                mensaje = mail.outbox[0]
                self.assertEqual(mensaje.to, [email])
                contenido = mensaje.alternatives[0][0]
                if rol == Rol.CLIENTE:
                    self.assertIn("¡Bienvenido, Nombre Nuevo!", contenido)
                    self.assertNotIn("Clave123!segura", contenido)
                else:
                    self.assertIn(Rol(rol).label, contenido)
                    self.assertIn(email, contenido)
                    self.assertIn("Clave123!segura", contenido)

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

    def test_crear_y_actualizar_usuario_rechazan_numeros_en_el_nombre(self):
        with self.assertRaisesMessage(BusinessError, "solo puede contener letras"):
            crear("Laura2", "laura2@example.com", "3001234567", Rol.CLIENTE, "Clave123!segura")
        self.assertFalse(Usuario.objects.filter(email="laura2@example.com").exists())

        usuario = crear("Laura Gomez", "laura@example.com", "3001234567", Rol.CLIENTE, "Clave123!segura")
        with self.assertRaisesMessage(BusinessError, "solo puede contener letras"):
            actualizar(usuario.pk, "Laura 2", usuario.email, "3001234567", Rol.CLIENTE)
        usuario.refresh_from_db()
        self.assertEqual(usuario.name, "Laura Gomez")

    def test_crear_y_actualizar_usuario_exigen_telefono_de_10_digitos(self):
        for telefono in ("", "300123", "3001234567x", "30012345678"):
            with self.subTest(telefono=telefono):
                with self.assertRaisesMessage(BusinessError, "teléfono"):
                    crear("Laura Gomez", "laura@example.com", telefono, Rol.CLIENTE, "Clave123!segura")
        self.assertFalse(Usuario.objects.filter(email="laura@example.com").exists())

        usuario = crear("Laura Gomez", "laura@example.com", "3167676345", Rol.CLIENTE, "Clave123!segura")
        with self.assertRaisesMessage(BusinessError, "exactamente 10"):
            actualizar(usuario.pk, "Laura Gomez", usuario.email, "12345", Rol.CLIENTE)
        usuario.refresh_from_db()
        self.assertEqual(usuario.telefono, "3167676345")

    def test_desactivar_perfil_cierra_sesion_y_conserva_usuario(self):
        usuario = self.crear_usuario()
        self.client.force_login(usuario)

        respuesta = self.client.post("/perfil/desactivar", {"confirmacion": "DESACTIVAR"})

        usuario.refresh_from_db()
        self.assertRedirects(respuesta, "/login", fetch_redirect_response=False)
        self.assertEqual(usuario.estado, EstadoUsuario.INACTIVO)
        self.assertTrue(Usuario.objects.filter(pk=usuario.pk).exists())
        self.assertFalse("_auth_user_id" in self.client.session)
