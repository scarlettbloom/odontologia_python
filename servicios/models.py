from django.db import models


class Servicio(models.Model):
    """Tratamientos odontológicos ofrecidos (tabla `servicio`)."""

    id_servicio = models.AutoField(primary_key=True, db_column="idservicio")
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(null=True, blank=True)
    costo = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        db_table = "servicio"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre
