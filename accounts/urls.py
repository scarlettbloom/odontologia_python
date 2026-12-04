from django.urls import path

from . import views

urlpatterns = [
    path("login", views.login_view, name="login"),
    path("register", views.register_view, name="register"),
    path(
        "cuenta/establecer-contrasena/<str:uidb64>/<str:token>",
        views.establecer_contrasena_staff,
        name="establecer_contrasena_staff",
    ),
    path("logout", views.logout_view, name="logout"),
    path("perfil", views.perfil, name="perfil"),
    path("perfil/desactivar", views.desactivar_perfil, name="desactivar_perfil"),
    path("post-login", views.post_login, name="post_login"),
    path("completar-telefono", views.completar_telefono, name="completar_telefono"),
    path("api/auth/login", views.api_login),
    path("api/auth/registro", views.api_registro),
    path("admin/usuarios", views.usuarios_index, name="usuarios"),
    path("admin/usuarios/reporte/<str:formato>", views.usuarios_reporte),
    path("admin/usuarios/<int:id_usuario>", views.usuario_detalle),
    path("admin/usuarios/<int:id_usuario>/estado", views.usuario_estado),
]
