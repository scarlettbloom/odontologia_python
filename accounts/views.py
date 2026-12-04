import json

from allauth.account.signals import user_logged_in  # noqa: F401  (señales registradas en apps.ready)
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.tokens import default_token_generator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from core import reportes
from core.decorators import rol_requerido
from core.exceptions import BusinessError
from core.utils import flash_error, flash_ok, fmt_dt, parse_fecha, url_panel

from . import jwt as jwt_util
from . import services
from .backends import password_valida
from .forms import DesactivarCuentaForm, EstablecerContrasenaForm, PerfilForm, RegistroForm, TelefonoGoogleForm
from .models import EstadoUsuario, Rol, Usuario
from .signals import enviar_bienvenida_verificada


# ── Login / registro / logout ───────────────────────────────────────
def login_view(request):
    if request.method == "POST":
        email = request.POST.get("email", "").strip()
        password = request.POST.get("password", "")
        usuario = authenticate(request, email=email, password=password)
        if usuario:
            if not services.correo_verificado_o_no_requerido(usuario):
                services.enviar_verificacion_email(usuario, request)
                return render(request, "auth/verificacion_pendiente.html", {
                    "email": usuario.email,
                    "mensaje": (
                        "Por favor, verifica tu correo para poder continuar, "
                        "se te envio un correo a la direccion con la que te registraste"
                    ),
                })
            login(request, usuario, backend="accounts.backends.UsuarioBackend")
            return redirect(url_panel(usuario.rol))
        candidato = Usuario.objects.filter(email__iexact=email).first()
        if candidato and password_valida(candidato, password):
            if not services.correo_verificado_o_no_requerido(candidato):
                services.enviar_verificacion_email(candidato, request)
                return render(request, "auth/verificacion_pendiente.html", {
                    "email": candidato.email,
                    "mensaje": (
                        "Por favor, verifica tu correo para poder continuar, "
                        "se te envio un correo a la direccion con la que te registraste"
                    ),
                })
            if candidato.desactivada_por_usuario:
                services.reactivar_cuenta(candidato)
                login(request, candidato, backend="accounts.backends.UsuarioBackend")
                flash_ok(request, "Tu cuenta fue reactivada correctamente.")
                return redirect(url_panel(candidato.rol))
        if candidato and not candidato.is_active and password_valida(candidato, password):
            error = "Esta cuenta esta desactivada."
        else:
            error = "Credenciales invalidas"
        return render(request, "auth/login.html", {"error": error})
    if request.GET.get("password_set") == "1":
        mensaje = "Tu contraseña se actualizó. Ya puedes iniciar sesión."
    elif request.GET.get("email_confirmed") == "1":
        mensaje = "Tu correo fue verificado. Ya puedes iniciar sesión."
    else:
        mensaje = None
    return render(request, "auth/login.html", {"mensaje": mensaje})


def register_view(request):
    if request.method == "POST":
        form = RegistroForm(request.POST)
        if not form.is_valid():
            ctx = {"form": form, "datos": request.POST}
            if "email" in form.errors:
                ctx["email_error"] = "Ingresa un correo electrónico válido para mantener segura tu cuenta."
            if "password" in form.errors:
                ctx["password_error"] = "La contrasena debe incluir una mayuscula, al menos tres numeros y un caracter especial."
            return render(request, "auth/register.html", ctx)
        try:
            usuario = services.registrar_cliente(**form.cleaned_data)
        except BusinessError:
            return render(request, "auth/register.html", {
                "form": form, "datos": request.POST,
                "error": "Este correo ya está registrado. Si ya tienes una cuenta, inicia sesión."})
        services.enviar_verificacion_email(usuario, request)
        return render(request, "auth/verificacion_pendiente.html", {
            "email": usuario.email,
            "mensaje": (
                "Por favor, verifica tu correo para poder continuar, "
                "se te envio un correo a la direccion con la que te registraste"
            ),
        })
    return render(request, "auth/register.html")


# The expiring, single-use reset token in the URL authorizes this password change.
@csrf_exempt
@require_http_methods(["GET", "POST"])
def establecer_contrasena_staff(request, uidb64, token):
    try:
        user_id = force_str(urlsafe_base64_decode(uidb64))
        usuario = Usuario.objects.get(pk=user_id)
    except (TypeError, ValueError, OverflowError, UnicodeDecodeError, Usuario.DoesNotExist):
        usuario = None

    token_valido = (
        usuario is not None
        and usuario.is_active
        and usuario.rol in (Rol.EMPLEADO, Rol.ADMINISTRADOR, Rol.CLIENTE)
        and services.correo_verificado(usuario)
        and default_token_generator.check_token(usuario, token)
    )
    if not token_valido:
        respuesta = render(
            request,
            "auth/establecer_contrasena_staff.html",
            {"enlace_invalido": True},
            status=400,
        )
        respuesta["Referrer-Policy"] = "no-referrer"
        respuesta["Cache-Control"] = "no-store"
        return respuesta

    form = EstablecerContrasenaForm(
        request.POST if request.method == "POST" else None
    )
    if request.method == "POST" and form.is_valid():
        usuario.set_password(form.cleaned_data["password1"])
        usuario.save(update_fields=["password", "updated_at"])
        return redirect("/login?password_set=1")

    respuesta = render(
        request,
        "auth/establecer_contrasena_staff.html",
        {"form": form},
    )
    respuesta["Referrer-Policy"] = "no-referrer"
    respuesta["Cache-Control"] = "no-store"
    return respuesta


@require_POST
def logout_view(request):
    logout(request)
    return redirect("/login")


@login_required
def post_login(request):
    """Destino tras login con Google: panel según rol."""
    if request.user.rol == Rol.CLIENTE and not request.user.telefono:
        return redirect("/completar-telefono")
    return redirect(url_panel(request.user.rol))


@login_required
def completar_telefono(request):
    if request.user.rol != Rol.CLIENTE or request.user.telefono:
        return redirect(url_panel(request.user.rol))

    form = TelefonoGoogleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        request.user.telefono = form.cleaned_data["telefono"]
        request.user.save(update_fields=["telefono", "updated_at"])
        return redirect(url_panel(request.user.rol))
    return render(request, "auth/completar_telefono.html", {"form": form})


@rol_requerido(Rol.ADMINISTRADOR, Rol.EMPLEADO, Rol.CLIENTE)
def perfil(request):
    form = PerfilForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        email_cambio = request.user.email.lower() != form.cleaned_data["email"].lower()
        nueva_password = form.cleaned_data["nueva_password"] or None
        services.actualizar_perfil(
            request.user,
            form.cleaned_data["nombre"],
            form.cleaned_data["apellido"],
            form.cleaned_data["email"],
            form.cleaned_data["telefono"],
            nueva_password,
        )
        if email_cambio:
            usuario = request.user
            services.enviar_verificacion_email(usuario, request)
            if usuario.rol == Rol.CLIENTE:
                logout(request)
                return render(request, "auth/verificacion_pendiente.html", {
                    "email": usuario.email,
                    "mensaje": (
                        "Por favor, verifica tu correo para poder continuar, "
                        "se te envio un correo a la direccion con la que te registraste"
                    ),
                })
            if nueva_password:
                update_session_auth_hash(request, usuario)
            flash_ok(request, "Tu perfil se actualizó correctamente.")
            return redirect("/perfil")
        if nueva_password:
            update_session_auth_hash(request, request.user)
        flash_ok(request, "Tu perfil se actualizó correctamente.")
        return redirect("/perfil")
    return render(request, "auth/perfil.html", {"form": form})


@rol_requerido(Rol.ADMINISTRADOR, Rol.EMPLEADO, Rol.CLIENTE)
@require_POST
def desactivar_perfil(request):
    form = DesactivarCuentaForm(request.POST)
    if not form.is_valid():
        flash_error(request, "Confirma la desactivación escribiendo DESACTIVAR.")
        return redirect("/perfil")
    try:
        services.desactivar_cuenta(request.user)
    except BusinessError as e:
        flash_error(request, str(e))
        return redirect("/perfil")
    logout(request)
    flash_ok(request, "Tu cuenta fue desactivada. Puedes reactivarla al iniciar sesión.")
    return redirect("/login")


# ── API REST /api/auth/** ───────────────────────────────────────────
def _auth_json(usuario, status=200):
    return JsonResponse({
        "token": jwt_util.generar_token(usuario), "id": usuario.pk, "nombre": usuario.name, "email": usuario.email,
        "rol": usuario.rol.upper(), "redirectUrl": url_panel(usuario.rol)}, status=status)


def _json_body(request):
    try:
        return json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return {}


@csrf_exempt
@require_POST
def api_login(request):
    d = _json_body(request)
    usuario = authenticate(request, email=d.get("email"), password=d.get("password"))
    if not usuario:
        return JsonResponse({"error": "Credenciales invalidas"}, status=401)
    if not services.correo_verificado_o_no_requerido(usuario):
        services.enviar_verificacion_email(usuario, request)
        return JsonResponse(
            {
                "error": (
                    "Por favor, verifica tu correo para poder continuar, "
                    "se te envio un correo a la direccion con la que te registraste"
                )
            },
            status=403,
        )
    return _auth_json(usuario)


@csrf_exempt
@require_POST
def api_registro(request):
    form = RegistroForm({k: v for k, v in _json_body(request).items()})
    if not form.is_valid():
        return JsonResponse({"error": "Datos inválidos", "detalles": form.errors.get_json_data()}, status=400)
    try:
        usuario = services.registrar_cliente(**form.cleaned_data)
    except BusinessError as e:
        return JsonResponse({"error": str(e)}, status=400)
    services.enviar_verificacion_email(usuario, request)
    return JsonResponse({
        "mensaje": (
            "Por favor, verifica tu correo para poder continuar, "
            "se te envio un correo a la direccion con la que te registraste"
        ),
        "email": usuario.email,
    }, status=202)


# ── Administración de usuarios (/admin/usuarios) ────────────────────
def _filtros_usuarios(request):
    g = request.GET
    return dict(search=g.get("search", ""), rol=g.get("rol") or None, estado=g.get("estado") or None,
                fecha_desde=parse_fecha(g.get("fechaDesde")), fecha_hasta=parse_fecha(g.get("fechaHasta")))


@rol_requerido(Rol.ADMINISTRADOR)
def usuarios_index(request):
    if request.method == "POST":
        p = request.POST
        try:
            usuario = services.crear(p.get("name", "").strip(), p.get("email", "").strip(), p.get("telefono"),
                                     p.get("rol", Rol.CLIENTE), p.get("password", ""))
            if usuario.rol in (Rol.EMPLEADO, Rol.ADMINISTRADOR):
                enviar_bienvenida_verificada(usuario, request)
                flash_ok(request, "Usuario creado correctamente.")
                return redirect("/admin/usuarios")
            services.enviar_verificacion_email(usuario, request)
            return render(request, "auth/verificacion_pendiente.html", {
                "email": usuario.email,
                "mensaje": (
                    "Se envio un correo de verificacion a la direccion que registraste, "
                    "por favor avisale a la persona duena del correo, para que termine "
                    "el registro de forma exitosa"
                ),
                "url_regresar": "/admin/usuarios",
                "texto_regresar": "Volver a usuarios",
                "mostrar_instrucciones_verificacion": False,
            })
        except BusinessError as e:
            flash_error(request, str(e))
        return redirect("/admin/usuarios")
    f = _filtros_usuarios(request)
    return render(request, "usuarios/index.html", {
        "usuarios": services.buscar_con_filtros(**f), "roles": Rol.choices, "estados": EstadoUsuario.choices,
        "f": request.GET})


@rol_requerido(Rol.ADMINISTRADOR)
@require_http_methods(["PUT", "DELETE"])
def usuario_detalle(request, id_usuario):
    usuario_actualizado = get_object_or_404(Usuario, pk=id_usuario)
    try:
        if request.method == "PUT":
            p = request.POST
            email_cambio = usuario_actualizado.email.lower() != p.get("email", "").strip().lower()
            usuario_actualizado = services.actualizar(
                id_usuario,
                p.get("name", "").strip(),
                p.get("email", "").strip(),
                p.get("telefono"),
                p.get("rol", Rol.CLIENTE),
                p.get("password"),
            )
            if email_cambio:
                services.enviar_verificacion_email(usuario_actualizado, request)
                if (
                    usuario_actualizado.pk == request.user.pk
                    and usuario_actualizado.rol == Rol.CLIENTE
                ):
                    logout(request)
                    return render(request, "auth/verificacion_pendiente.html", {
                        "email": usuario_actualizado.email,
                        "mensaje": (
                            "Por favor, verifica tu correo para poder continuar, "
                            "se te envio un correo a la direccion con la que te registraste"
                        ),
                    })
            flash_ok(request, "Usuario actualizado correctamente.")
        else:
            services.eliminar(id_usuario)
            flash_ok(request, "Usuario eliminado correctamente.")
    except BusinessError as e:
        flash_error(request, str(e))
    return redirect("/admin/usuarios")


@rol_requerido(Rol.ADMINISTRADOR)
@require_http_methods(["PATCH"])
def usuario_estado(request, id_usuario):
    get_object_or_404(Usuario, pk=id_usuario)
    try:
        u = services.toggle_estado(id_usuario, request.user.pk)
        flash_ok(request, f"Usuario {'activado' if u.is_active else 'desactivado'} correctamente.")
    except BusinessError as e:
        flash_error(request, str(e))
    return redirect("/admin/usuarios")


@rol_requerido(Rol.ADMINISTRADOR)
def usuarios_reporte(request, formato):
    qs = services.buscar_con_filtros(**_filtros_usuarios(request))
    filas = [[u.pk, u.name, u.email, u.telefono or "-", u.get_rol_display(), u.estado or "ACTIVO", fmt_dt(u.created_at)] for u in qs]
    g = request.GET
    crit = reportes.filtros(Búsqueda=g.get("search"), Rol=g.get("rol"), Estado=g.get("estado"),
                            Desde=g.get("fechaDesde"), Hasta=g.get("fechaHasta"))
    return reportes.respuesta_reporte(formato, "Reporte de usuarios",
                                      ["ID", "Nombre", "Correo", "Teléfono", "Rol", "Estado", "Registro"], filas, crit, "usuarios")
