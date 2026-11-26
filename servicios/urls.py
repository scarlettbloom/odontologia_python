from django.urls import path

from . import views

urlpatterns = [
    path("servicios", views.servicios_index, name="servicios"),
    path("servicios/publicos", views.servicios_publicos, name="servicios_publicos_lista"),
    path("servicios/publicos/<int:id_servicio>", views.servicio_publico_detalle, name="servicio_publico_detalle"),
    path("servicios/reporte/<str:formato>", views.servicios_reporte),
    path("servicios/<int:id_servicio>", views.servicio_detalle),
]
