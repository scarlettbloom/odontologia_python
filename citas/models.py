from django.db import models


class EstadoCita(models.TextChoices):
    PENDIENTE = "PENDIENTE", "Pendiente"
    CONFIRMADA = "CONFIRMADA", "Confirmada"
    CANCELADA = "CANCELADA", "Cancelada"
    ATENDIDA = "ATENDIDA", "Atendida"


class Cita(models.Model):
    """Cita odontológica (tabla `cita`)."""

    id_cita = models.AutoField(primary_key=True, db_column="idcita")
    fecha_entrada = models.DateTimeField(null=True)
    fecha_salida = models.DateTimeField(null=True)
    fecha_cancelacion = models.DateTimeField(null=True, blank=True)
    estado = models.CharField(max_length=20, choices=EstadoCita.choices, default=EstadoCita.PENDIENTE)
    tipo = models.CharField(max_length=50, null=True, blank=True)
    cliente = models.ForeignKey("accounts.Cliente", on_delete=models.PROTECT, null=True, db_column="idcliente")
    servicio = models.ForeignKey("servicios.Servicio", on_delete=models.PROTECT, null=True, db_column="idservicio")

    class Meta:
        db_table = "cita"
        ordering = ["-fecha_entrada"]

    def __str__(self):
        return f"Cita {self.pk} - {self.fecha_entrada}"
