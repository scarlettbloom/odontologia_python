from django.urls import path

from . import views as v

urlpatterns = []
for panel in ("admin", "empleado"):
    k = {"panel": panel}
    urlpatterns += [
        path(f"{panel}/doctores", v.doctores_lista, k),
        path(f"{panel}/doctores/reporte/<str:formato>", v.doctores_reporte, k),
        path(f"{panel}/doctores/nuevo", v.doctor_crear, k),
        path(f"{panel}/doctores/<int:id_doctor>/editar", v.doctor_editar, k),
        path(f"{panel}/doctores/<int:id_doctor>/estado", v.doctor_cambiar_estado, k),
        path(f"{panel}/doctores/<int:id_doctor>/eliminar", v.doctor_eliminar, k),
        path(f"{panel}/doctores/<int:id_doctor>/reenviar-verificacion", v.doctor_verificacion_reenviar, k),
        path(f"{panel}/citas", v.citas_lista, k),
        path(f"{panel}/citas/calendario", v.citas_calendario, k),
        path(f"{panel}/citas/reporte/<str:formato>", v.citas_reporte, k),
        path(f"{panel}/citas/<int:id_cita>/editar", v.cita_editar, k),
        path(f"{panel}/citas/<int:id_cita>/pdf", v.cita_pdf, k),
        path(f"{panel}/citas/pdf/<int:id_cita>", v.cita_pdf, k),
        path(f"{panel}/citas/<int:id_cita>/excel", v.cita_excel, k),
        path(f"{panel}/citas/<int:id_cita>", v.cita_detalle, k),
        path(f"{panel}/historial-citas", v.historial_lista, k),
        path(f"{panel}/historial-citas/<int:id_cita>/restaurar", v.historial_restaurar, k),
        path(f"{panel}/historial-citas/<int:id_cita>", v.historial_detalle, k),
        path(f"{panel}/historial-citas/reporte/<str:formato>", v.historial_reporte, k),
    ]
urlpatterns += [
    path("doctor/verificar-email/<str:token>", v.doctor_verificar_email, name="doctor_verificar_email"),
    path("cliente/citas", v.cliente_citas),
    path("cliente/citas/calendario", v.citas_calendario, {"panel": "cliente"}),
    path("cliente/citas/reporte/<str:formato>", v.cliente_reporte),
    path("cliente/citas/<int:id_cita>/editar", v.cliente_editar),
    path("cliente/citas/<int:id_cita>/pdf", v.cliente_pdf),
    path("cliente/citas/<int:id_cita>", v.cliente_detalle),
    path("cliente/historial-citas", v.cliente_historial),
    path("cliente/historial-citas/reporte/<str:formato>", v.cliente_historial_reporte),
]
