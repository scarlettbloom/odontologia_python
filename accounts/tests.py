from urllib.parse import urlsplit
from unittest import skipUnless

from django.db import IntegrityError, connection, transaction
from django.core import mail
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse

from allauth.account.models import EmailAddress, EmailConfirmationHMAC
from core.exceptions import BusinessError

from .forms import PerfilForm
from .models import EstadoUsuario, Rol, Usuario
from .passwords import crear_url_establecer_contrasena
from .services import actualizar, actualizar_perfil, crear, desactivar_cuenta, reactivar_cuenta
from core.emails import enviar_bienvenida_usuario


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
        self.assertContains(respuesta, "Por favor, verifica tu correo")
        usuario = Usuario.objects.get(email="laura.registro@example.com")
        self.assertEqual(usuario.telefono, telefono)
        correo = EmailAddress.objects.get(user=usuario, email=usuario.email)
        self.assertTrue(correo.primary)
        self.assertFalse(correo.verified)
        inicio_sesion = self.client.post(
            "/login",
            {"email": usuario.email, "password": "Clave123!segura"},
        )
        self.assertEqual(inicio_sesion.status_code, 200)
        self.assertContains(inicio_sesion, "Por favor, verifica tu correo")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_confirmar_correo_habilita_login_y_envia_bienvenida(self):
        self.client.post(
            "/register",
            {
                "nombre": "Mario",
                "apellido": "Lopez",
                "email": "mario.confirmar@example.com",
                "telefono": "3181234567",
                "password": "Clave123!segura",
            },
        )
        usuario = Usuario.objects.get(email="mario.confirmar@example.com")
        correo = EmailAddress.objects.get(user=usuario)
        confirmacion = EmailConfirmationHMAC.create(correo)

        url_confirmacion = reverse("account_confirm_email", args=[confirmacion.key])
        confirmacion_abierta = self.client.get(url_confirmacion)
        self.assertEqual(confirmacion_abierta.status_code, 200)
        respuesta = self.client.post(url_confirmacion)

        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(respuesta["Location"], "/login?email_confirmed=1")
        correo.refresh_from_db()
        usuario.refresh_from_db()
        self.assertTrue(correo.verified)
        self.assertTrue(correo.primary)
        self.assertTrue(usuario.bienvenida_enviada)
        self.assertEqual(len(mail.outbox), 2)
        contenido_bienvenida = mail.outbox[1].alternatives[0][0]
        self.assertIn(
            "Ya puedes iniciar sesión para agendar y consultar tus citas odontológicas.",
            contenido_bienvenida,
        )
        self.assertNotIn("Definir o cambiar mi contraseña", contenido_bienvenida)
        self.assertNotIn("/accounts/password/reset/", contenido_bienvenida)
        self.assertNotIn("Clave123!segura", contenido_bienvenida)

        respuesta_login = self.client.post(
            "/login",
            {"email": usuario.email, "password": "Clave123!segura"},
        )
        self.assertEqual(respuesta_login.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    def test_api_registro_no_entrega_token_hasta_verificar_email(self):
        datos = {
            "nombre": "Sofia",
            "apellido": "Perez",
            "email": "sofia.api@example.com",
            "telefono": "3191234567",
            "password": "Clave123!segura",
        }

        registro = self.client.post("/api/auth/registro", datos, content_type="application/json")
        ingreso = self.client.post("/api/auth/login", datos, content_type="application/json")

        self.assertEqual(registro.status_code, 202)
        self.assertNotIn("token", registro.json())
        self.assertEqual(ingreso.status_code, 403)
        self.assertNotIn("token", ingreso.json())
        from .jwt import generar_token, usuario_desde_token

        usuario = Usuario.objects.get(email=datos["email"])
        self.assertIsNone(usuario_desde_token(generar_token(usuario)))

    def test_empleados_y_administradores_pueden_iniciar_sesion_sin_verificar_email(self):
        casos = (
            (Rol.EMPLEADO, "/empleado/citas"),
            (Rol.ADMINISTRADOR, "/admin/citas"),
        )

        from .jwt import usuario_desde_token

        for rol, destino in casos:
            with self.subTest(rol=rol):
                email = f"{rol.lower()}@example.com"
                usuario = Usuario.objects.create_user(
                    email,
                    "Clave123!segura",
                    name="Usuario interno",
                    rol=rol,
                )
                self.assertTrue(
                    EmailAddress.objects.get(user=usuario, email=email).verified
                )

                ingreso_web = self.client.post(
                    "/login",
                    {"email": email, "password": "Clave123!segura"},
                )
                self.assertRedirects(
                    ingreso_web,
                    destino,
                    fetch_redirect_response=False,
                )
                self.assertEqual(
                    self.client.session["_auth_user_id"],
                    str(usuario.pk),
                )
                self.client.logout()

                ingreso_api = self.client.post(
                    "/api/auth/login",
                    {"email": email, "password": "Clave123!segura"},
                    content_type="application/json",
                )
                self.assertEqual(ingreso_api.status_code, 200)
                self.assertEqual(
                    usuario_desde_token(ingreso_api.json()["token"]).pk,
                    usuario.pk,
                )

    def test_solicitud_de_restablecimiento_solo_envia_correo_a_empleados_y_admins(self):
        casos = (
            (Rol.EMPLEADO, "empleado.reset@example.com", True),
            (Rol.ADMINISTRADOR, "admin.reset@example.com", True),
            (Rol.CLIENTE, "cliente.reset@example.com", False),
        )

        for rol, email, debe_enviar in casos:
            usuario = Usuario.objects.create_user(
                email,
                "Clave123!segura",
                name="Usuario de prueba",
                rol=rol,
            )
            EmailAddress.objects.get_or_create(
                user=usuario,
                email=email,
                defaults={"primary": True, "verified": True},
            )

            respuesta = self.client.post(
                reverse("account_reset_password"),
                {"email": email},
            )

            self.assertEqual(respuesta.status_code, 302)
            self.assertEqual(bool(mail.outbox), debe_enviar)
            if debe_enviar:
                self.assertEqual(mail.outbox[0].to, [email])
                self.assertIn(
                    "/cuenta/establecer-contrasena/",
                    mail.outbox[0].alternatives[0][0],
                )
                self.assertNotIn(
                    "Clave123!segura",
                    mail.outbox[0].alternatives[0][0],
                )
            mail.outbox.clear()

    def test_enlace_de_bienvenida_staff_establece_contrasena_una_sola_vez(self):
        usuario = Usuario.objects.create_user(
            "empleado.bienvenida@example.com",
            "Clave123!segura",
            name="Empleado Prueba",
            rol=Rol.EMPLEADO,
        )
        request = RequestFactory().get("/")
        password_url = crear_url_establecer_contrasena(request, usuario)
        enviado = enviar_bienvenida_usuario(
            usuario.email,
            usuario.name,
            usuario.rol,
            password_url,
        )

        self.assertTrue(enviado)
        contenido = mail.outbox[0].alternatives[0][0]
        self.assertIn(usuario.email, contenido)
        self.assertIn("Empleado", contenido)
        self.assertIn(password_url, contenido)
        self.assertNotIn("Clave123!segura", contenido)

        ruta = urlsplit(password_url).path
        csrf_client = Client(enforce_csrf_checks=True)
        respuesta_formulario = csrf_client.get(ruta)
        self.assertEqual(respuesta_formulario.status_code, 200)
        respuesta_guardado = csrf_client.post(
            ruta,
            {
                "password1": "NuevaClave123!segura",
                "password2": "NuevaClave123!segura",
            },
            HTTP_ORIGIN="null",
        )
        self.assertEqual(respuesta_guardado.status_code, 302)
        self.assertEqual(respuesta_guardado["Location"], "/login?password_set=1")

        usuario.refresh_from_db()
        self.assertTrue(usuario.check_password("NuevaClave123!segura"))
        self.assertFalse(usuario.check_password("Clave123!segura"))
        respuesta_reutilizado = self.client.get(ruta)
        self.assertEqual(respuesta_reutilizado.status_code, 400)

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

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Se envio un correo de verificacion")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["cliente.nuevo@example.com"])
        usuario = Usuario.objects.get(email="cliente.nuevo@example.com")
        self.assertEqual(usuario.telefono, telefono)
        correo = EmailAddress.objects.get(user=usuario, email=usuario.email)
        self.assertTrue(correo.primary)
        self.assertFalse(correo.verified)

    def test_alta_de_empleados_y_admins_verifica_correo_y_envia_bienvenida(self):
        administrador = Usuario.objects.create_user(
            "admin.alta@example.com",
            "Clave123!segura",
            name="Admin",
            rol=Rol.ADMINISTRADOR,
        )
        self.client.force_login(administrador)

        for rol in (Rol.EMPLEADO, Rol.ADMINISTRADOR):
            with self.subTest(rol=rol):
                mail.outbox.clear()
                email = f"{rol}@nuevo.example.com"
                respuesta = self.client.post(
                    "/admin/usuarios",
                    {
                        "name": "Usuario Nuevo",
                        "email": email,
                        "telefono": "3171234567",
                        "rol": rol,
                        "password": "Clave123!segura",
                    },
                )

                self.assertRedirects(
                    respuesta,
                    "/admin/usuarios",
                    fetch_redirect_response=False,
                )
                usuario = Usuario.objects.get(email=email)
                correo = EmailAddress.objects.get(user=usuario, email=email)
                self.assertTrue(correo.primary)
                self.assertTrue(correo.verified)
                self.assertTrue(usuario.bienvenida_enviada)
                self.assertEqual(len(mail.outbox), 1)
                self.assertEqual(mail.outbox[0].to, [email])
                self.assertIn(
                    "/cuenta/establecer-contrasena/",
                    mail.outbox[0].alternatives[0][0],
                )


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

    def test_cambiar_correo_del_perfil_requiere_verificacion_nueva(self):
        usuario = self.crear_usuario()
        correo_anterior = EmailAddress.objects.create(
            user=usuario,
            email=usuario.email,
            primary=True,
            verified=True,
        )

        actualizar_perfil(
            usuario,
            nombre="Nombre",
            apellido="Completo",
            email="nuevo@example.com",
            telefono=usuario.telefono,
        )

        correo_anterior.refresh_from_db()
        correo_nuevo = EmailAddress.objects.get(user=usuario, email="nuevo@example.com")
        self.assertFalse(correo_anterior.primary)
        self.assertFalse(correo_nuevo.verified)
        self.assertTrue(correo_nuevo.primary)

    def test_cambiar_correo_de_empleado_no_cierra_sesion_ni_bloquea_acceso(self):
        usuario = self.crear_usuario(Rol.EMPLEADO)
        self.client.force_login(usuario, backend="accounts.backends.UsuarioBackend")

        respuesta = self.client.post(
            "/perfil",
            {
                "nombre": "Nombre",
                "apellido": "Completo",
                "email": "nuevo.empleado@example.com",
                "telefono": usuario.telefono,
                "password_actual": "",
                "nueva_password": "",
                "confirmar_password": "",
            },
        )

        self.assertRedirects(respuesta, "/perfil", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/perfil").status_code, 200)
        correo_nuevo = EmailAddress.objects.get(
            user=usuario,
            email="nuevo.empleado@example.com",
        )
        self.assertTrue(correo_nuevo.verified)

    def test_crear_usuario_envia_bienvenida_segun_rol(self):
        for rol in (Rol.EMPLEADO, Rol.ADMINISTRADOR, Rol.CLIENTE):
            with self.subTest(rol=rol):
                mail.outbox.clear()
                email = f"{rol}@example.com"
                usuario = crear("Nombre Nuevo", email, "3001234567", rol, "Clave123!segura")

                correo = EmailAddress.objects.get(user=usuario)
                self.assertTrue(correo.primary)
                self.assertEqual(correo.verified, rol != Rol.CLIENTE)
                self.assertEqual(len(mail.outbox), 0)

    def test_cambiar_rol_de_cliente_a_staff_verifica_y_al_rebajar_lo_desverifica(self):
        usuario = self.crear_usuario()

        actualizado = actualizar(
            usuario.pk,
            "Nombre completo",
            usuario.email,
            usuario.telefono,
            Rol.EMPLEADO,
        )
        correo = EmailAddress.objects.get(user=actualizado, email=usuario.email)
        self.assertTrue(correo.verified)

        actualizar(
            usuario.pk,
            "Nombre completo",
            usuario.email,
            usuario.telefono,
            Rol.CLIENTE,
        )
        correo.refresh_from_db()
        self.assertFalse(correo.verified)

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
        EmailAddress.objects.create(
            user=usuario,
            email=usuario.email,
            primary=True,
            verified=True,
        )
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
