from django.contrib import admin

from .models import Conversacion, Mensaje


class MensajeInline(admin.TabularInline):
    model = Mensaje
    extra = 0
    readonly_fields = ("rol", "contenido", "creado_en")


@admin.register(Conversacion)
class ConversacionAdmin(admin.ModelAdmin):
    list_display = ("id", "usuario", "activa", "creada_en", "actualizada_en")
    list_filter = ("activa",)
    search_fields = ("usuario__email", "usuario__name")
    inlines = [MensajeInline]


@admin.register(Mensaje)
class MensajeAdmin(admin.ModelAdmin):
    list_display = ("id", "conversacion", "rol", "creado_en")
    list_filter = ("rol",)
