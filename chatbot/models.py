from django.conf import settings
from django.db import models


class Conversacion(models.Model):
    """Conversación de chat con Claudio por usuario autenticado."""

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="conversaciones_claudio",
    )
    activa = models.BooleanField(default=True)
    estado = models.JSONField(default=dict, blank=True)
    creada_en = models.DateTimeField(auto_now_add=True)
    actualizada_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-actualizada_en"]

    def __str__(self):
        return f"Conversación {self.pk} — {self.usuario}"


class Mensaje(models.Model):
    class Rol(models.TextChoices):
        USUARIO = "usuario", "Usuario"
        ASISTENTE = "asistente", "Asistente"
        SISTEMA = "sistema", "Sistema"

    conversacion = models.ForeignKey(Conversacion, on_delete=models.CASCADE, related_name="mensajes")
    rol = models.CharField(max_length=20, choices=Rol.choices)
    contenido = models.TextField()
    metadata = models.JSONField(default=dict, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["creado_en"]

    def __str__(self):
        return f"{self.rol}: {self.contenido[:60]}"
