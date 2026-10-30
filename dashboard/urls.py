from django.urls import path

from . import views

urlpatterns = [
    path("admin/dashboard", views.dashboard, name="dashboard_admin"),
    path("empleado/dashboard", views.dashboard, name="dashboard_empleado"),
]
