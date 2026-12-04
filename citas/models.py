from django.db import models


class EstadoCita(models.TextChoices):
    PENDIENTE = "PENDIENTE", "Pendiente"
    CONFIRMADA = "CONFIRMADA", "Confirmada"
    CANCELADA = "CANCELADA", "Cancelada"
    ATENDIDA = "ATENDIDA", "Atendida"


class Doctor(models.Model):
    """Doctor odontólogo (tabla `doctor`)."""

    id_doctor = models.AutoField(primary_key=True, db_column="iddoctor")
    nombre = models.CharField(max_length=100)
    apellido = models.CharField(max_length=100)
    rethus = models.CharField(max_length=50, unique=True, null=True, blank=True)
    email = models.EmailField(max_length=255, unique=True)
    telefono = models.CharField(max_length=20, null=True, blank=True)
    servicios = models.ManyToManyField("servicios.Servicio", blank=True, related_name="doctores")
    activo = models.BooleanField(default=True)
    email_verificado = models.BooleanField(default=False)
    bienvenida_enviada = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    updated_at = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        db_table = "doctor"
        ordering = ["apellido", "nombre"]

    def __str__(self):
        return f"Dr. {self.nombre} {self.apellido}"

    @property
    def nombre_completo(self):
        return f"Dr. {self.nombre} {self.apellido}"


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
    doctor = models.ForeignKey("citas.Doctor", on_delete=models.PROTECT, db_column="iddoctor")

    class Meta:
        db_table = "cita"
        ordering = ["-fecha_entrada"]

    def __str__(self):
        return f"Cita {self.pk} - {self.fecha_entrada}"
