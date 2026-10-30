from django.urls import path

from . import views

urlpatterns = [
    path("", views.pagina("pages/inicio.html"), name="inicio"),
    path("mision", views.pagina("pages/mision.html"), name="mision"),
    path("vision", views.pagina("pages/vision.html"), name="vision"),
    path("objetivos", views.pagina("pages/objetivos.html"), name="objetivos"),
    path("servicios-publicos", views.pagina("pages/servicios.html"), name="servicios_publicos"),
    path("error/403", views.error_403, name="error_403"),
]
