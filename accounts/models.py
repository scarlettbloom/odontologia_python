from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models


class Rol(models.TextChoices):
    # Valores en minúscula: compatibles con la columna `rol` del esquema Laravel/Java (RolConverter).
    ADMINISTRADOR = "administrador", "Administrador"
    EMPLEADO = "empleado", "Empleado"
    CLIENTE = "cliente", "Cliente"


class EstadoUsuario(models.TextChoices):
    ACTIVO = "ACTIVO", "Activo"
    INACTIVO = "INACTIVO", "Inactivo"


class UsuarioManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("El correo es obligatorio.")
        usuario = self.model(email=self.normalize_email(email), **extra)
        usuario.set_password(password)
        usuario.save(using=self._db)
        return usuario

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("rol", Rol.ADMINISTRADOR)
        extra.setdefault("is_superuser", True)
        extra.setdefault("name", "Administrador")
        return self.create_user(email, password, **extra)


class Usuario(AbstractBaseUser, PermissionsMixin):
    """Administradores, empleados y clientes (tabla `users`). El rol determina los permisos."""

    name = models.CharField(max_length=255)
    apellido = models.CharField(max_length=100, blank=True, default="")
    email = models.EmailField(max_length=255, unique=True)
    rol = models.CharField(max_length=20, choices=Rol.choices, default=Rol.CLIENTE)
    telefono = models.CharField(max_length=20, null=True, blank=True)
    estado = models.CharField(max_length=20, choices=EstadoUsuario.choices, default=EstadoUsuario.ACTIVO, null=True)
    desactivada_por_usuario = models.BooleanField(default=False)
    bienvenida_enviada = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    updated_at = models.DateTimeField(auto_now=True, null=True)

    objects = UsuarioManager()
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]

    class Meta:
        db_table = "users"

    @property
    def is_active(self):
        return self.estado is None or self.estado == EstadoUsuario.ACTIVO

    @property
    def activo(self):
        return self.is_active

    @property
    def is_staff(self):
        return self.rol == Rol.ADMINISTRADOR

    def __str__(self):
        return f"{self.name} <{self.email}>"


class Cliente(models.Model):
    """Ficha de cliente (tabla `cliente`), 1 a 1 con Usuario de rol CLIENTE."""

    id_cliente = models.AutoField(primary_key=True, db_column="idcliente")
    usuario = models.OneToOneField(Usuario, on_delete=models.CASCADE, db_column="id", null=True, related_name="cliente")
    servicio = models.ForeignKey(
        "servicios.Servicio", on_delete=models.SET_NULL, null=True, blank=True, db_column="idservicio"
    )

    class Meta:
        db_table = "cliente"

    def __str__(self):
        return self.usuario.name if self.usuario else f"Cliente {self.pk}"
