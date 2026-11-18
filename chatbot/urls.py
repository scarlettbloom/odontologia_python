from django.urls import path

from . import views

urlpatterns = [
    path("api/chatbot/abrir", views.abrir, name="chatbot_abrir"),
    path("api/chatbot/historial", views.historial_view, name="chatbot_historial"),
    path("api/chatbot/mensaje", views.mensaje, name="chatbot_mensaje"),
    path("api/chatbot/reiniciar", views.reiniciar, name="chatbot_reiniciar"),
    path("api/chatbot/estado", views.estado, name="chatbot_estado"),
]
