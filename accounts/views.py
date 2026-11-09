import json

from allauth.account.signals import user_logged_in  # noqa: F401  (señales registradas en apps.ready)
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from core import reportes
from core.decorators import rol_requerido
from core.exceptions import BusinessError
from core.utils import flash_error, flash_ok, fmt_dt, parse_fecha, url_panel

from . import jwt as jwt_util
from . import services
from .backends import password_valida
from .forms import DesactivarCuentaForm, PerfilForm, RegistroForm
from .models import EstadoUsuario, Rol, Usuario


# ── Login / registro / logout ───────────────────────────────────────
def login_view(request):
    if request.method == "POST":
        email = request.POST.get("email", "").strip()
        password = request.POST.get("password", "")
        usuario = authenticate(request, email=email, password=password)
        if usuario:
            login(request, usuario, backend="accounts.backends.UsuarioBackend")
            return redirect(url_panel(usuario.rol))
        candidato = Usuario.objects.filter(email__iexact=email).first()
        if candidato and candidato.desactivada_por_usuario and password_valida(candidato, password):
            services.reactivar_cuenta(candidato)
            login(request, candidato, backend="accounts.backends.UsuarioBackend")
            flash_ok(request, "Tu cuenta fue reactivada correctamente.")
            return redirect(url_panel(candidato.rol))
        if candidato and not candidato.is_active and password_valida(candidato, password):
            error = "Esta cuenta esta desactivada."
        else:
            error = "Credenciales invalidas"
        return render(request, "auth/login.html", {"error": error})
    return render(request, "auth/login.html")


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
            services.registrar_cliente(**form.cleaned_data)
        except BusinessError:
            return render(request, "auth/register.html", {
                "form": form, "datos": request.POST,
                "error": "Este correo ya está registrado. Si ya tienes una cuenta, inicia sesión."})
        return render(request, "auth/login.html", {"mensaje": "¡Registro exitoso! Tu cuenta ha sido creada correctamente."})
    return render(request, "auth/register.html")


@require_POST
def logout_view(request):
    logout(request)
    return redirect("/login")


@login_required
def post_login(request):
    """Destino tras login con Google: panel según rol."""
    return redirect(url_panel(request.user.rol))


@rol_requerido(Rol.ADMINISTRADOR, Rol.EMPLEADO, Rol.CLIENTE)
def perfil(request):
    form = PerfilForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        nueva_password = form.cleaned_data["nueva_password"] or None
        services.actualizar_perfil(
            request.user,
            form.cleaned_data["nombre"],
            form.cleaned_data["apellido"],
            form.cleaned_data["email"],
            form.cleaned_data["telefono"],
            nueva_password,
        )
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
    return _auth_json(usuario, 201)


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
            services.crear(p.get("name", "").strip(), p.get("email", "").strip(), p.get("telefono"),
                           p.get("rol", Rol.CLIENTE), p.get("password", ""))
            flash_ok(request, "Usuario creado correctamente.")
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
    get_object_or_404(Usuario, pk=id_usuario)
    try:
        if request.method == "PUT":
            p = request.POST
            services.actualizar(id_usuario, p.get("name", "").strip(), p.get("email", "").strip(), p.get("telefono"),
                                p.get("rol", Rol.CLIENTE), p.get("password"))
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
