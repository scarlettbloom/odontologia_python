from django.urls import path

from . import views

urlpatterns = [
    path("admin/dashboard", views.dashboard, name="dashboard_admin"),
    path("empleado/dashboard", views.dashboard, name="dashboard_empleado"),
    path("admin/dashboard/reporte/<str:formato>", views.dashboard_reporte, {"panel": "admin"}),
    path("empleado/dashboard/reporte/<str:formato>", views.dashboard_reporte, {"panel": "empleado"}),
]
