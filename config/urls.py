from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

handler403 = "core.views.error_403"

urlpatterns = [
    path("django-admin/", admin.site.urls),  # panel de Django (el prefijo /admin/ pertenece a las rutas del sistema)
    path("accounts/", include("allauth.urls")),  # Google OAuth2: /accounts/google/login/
    path("", include("core.urls")),
    path("", include("accounts.urls")),
    path("", include("servicios.urls")),
    path("", include("citas.urls")),
    path("", include("inventario.urls")),
    path("", include("dashboard.urls")),
    path("", include("chatbot.urls")),
]
# Imágenes de productos subidas (en producción servir /uploads/ desde Nginx).
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
