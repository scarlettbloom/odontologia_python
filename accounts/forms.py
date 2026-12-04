import re

from django import forms

from .backends import password_valida
from .models import Usuario

SOLO_LETRAS = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ ]+$")
CLAVE_FUERTE = re.compile(r"^(?=.*[A-Z])(?=(?:.*\d){3,})(?=.*[^A-Za-z0-9]).+$")


class RegistroForm(forms.Form):
    """Mismas validaciones que RegistroRequest.java."""

    nombre = forms.CharField(max_length=100, error_messages={"required": "El nombre es obligatorio"})
    apellido = forms.CharField(max_length=100, error_messages={"required": "El apellido es obligatorio"})
    email = forms.EmailField(
        error_messages={"required": "El correo es obligatorio",
                        "invalid": "Ingresa un correo electrónico válido para mantener segura tu cuenta."}
    )
    telefono = forms.CharField(error_messages={"required": "El telefono es obligatorio"})
    password = forms.CharField(min_length=6, error_messages={"required": "La contrasena es obligatoria",
                                                             "min_length": "La contrasena debe tener al menos 6 caracteres"})

    def clean_nombre(self):
        v = self.cleaned_data["nombre"]
        if not SOLO_LETRAS.match(v):
            raise forms.ValidationError("El nombre solo puede contener letras y espacios")
        return v

    def clean_apellido(self):
        v = self.cleaned_data["apellido"]
        if not SOLO_LETRAS.match(v):
            raise forms.ValidationError("El apellido solo puede contener letras y espacios")
        return v

    def clean_telefono(self):
        v = self.cleaned_data["telefono"]
        if not re.fullmatch(r"[0-9]{10}", v):
            raise forms.ValidationError("El numero de telefono debe tener exactamente 10 digitos")
        return v

    def clean_password(self):
        v = self.cleaned_data["password"]
        if not CLAVE_FUERTE.match(v):
            raise forms.ValidationError(
                "La contrasena debe incluir una mayuscula, al menos tres numeros y un caracter especial.")
        return v


class TelefonoGoogleForm(forms.Form):
    telefono = forms.CharField(max_length=10, label="Numero de celular")

    def clean_telefono(self):
        telefono = self.cleaned_data["telefono"].strip()
        if not re.fullmatch(r"[0-9]{10}", telefono):
            raise forms.ValidationError("El numero de celular debe tener exactamente 10 digitos.")
        return telefono


class EstablecerContrasenaForm(forms.Form):
    password1 = forms.CharField(
        min_length=6,
        label="Nueva contraseña",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label="Confirmar contraseña",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean_password1(self):
        password = self.cleaned_data["password1"]
        if not CLAVE_FUERTE.fullmatch(password):
            raise forms.ValidationError(
                "La contraseña debe incluir una mayúscula, al menos tres números "
                "y un carácter especial."
            )
        return password

    def clean(self):
        datos = super().clean()
        password1 = datos.get("password1")
        password2 = datos.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "Las contraseñas no coinciden.")
        return datos


class PerfilForm(forms.Form):
    nombre = forms.CharField(max_length=100)
    apellido = forms.CharField(max_length=100, required=False)
    email = forms.EmailField()
    telefono = forms.CharField(max_length=20)
    password_actual = forms.CharField(required=False, widget=forms.PasswordInput)
    nueva_password = forms.CharField(required=False, min_length=6, widget=forms.PasswordInput)
    confirmar_password = forms.CharField(required=False, widget=forms.PasswordInput)

    def __init__(self, *args, user, **kwargs):
        self.user = user
        initial = kwargs.setdefault("initial", {})
        apellido = user.apellido
        nombre = user.name
        if apellido and nombre.endswith(f" {apellido}"):
            nombre = nombre[: -(len(apellido) + 1)]
        initial.setdefault("nombre", nombre)
        initial.setdefault("apellido", apellido)
        initial.setdefault("email", user.email)
        initial.setdefault("telefono", user.telefono or "")
        super().__init__(*args, **kwargs)

    def clean_nombre(self):
        nombre = self.cleaned_data["nombre"].strip()
        if not SOLO_LETRAS.fullmatch(nombre):
            raise forms.ValidationError("El nombre solo puede contener letras y espacios.")
        return nombre

    def clean_apellido(self):
        apellido = self.cleaned_data["apellido"].strip()
        if apellido and not SOLO_LETRAS.fullmatch(apellido):
            raise forms.ValidationError("El apellido solo puede contener letras y espacios.")
        return apellido

    def clean_email(self):
        email = self.cleaned_data["email"].strip()
        if Usuario.objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError("Ya existe otra cuenta con ese correo.")
        return email

    def clean_telefono(self):
        telefono = self.cleaned_data["telefono"].strip()
        if not re.fullmatch(r"[0-9]{10}", telefono):
            raise forms.ValidationError("El número de celular debe tener exactamente 10 dígitos.")
        return telefono

    def clean(self):
        datos = super().clean()
        password_actual = datos.get("password_actual", "")
        nueva_password = datos.get("nueva_password", "")
        confirmar_password = datos.get("confirmar_password", "")

        if nueva_password or confirmar_password:
            if not nueva_password:
                self.add_error("nueva_password", "Ingresa la nueva contraseña.")
            if nueva_password != confirmar_password:
                self.add_error("confirmar_password", "Las contraseñas no coinciden.")
            if nueva_password and not CLAVE_FUERTE.fullmatch(nueva_password):
                self.add_error(
                    "nueva_password",
                    "Debe incluir una mayúscula, al menos tres números y un carácter especial.",
                )
            if self.user.has_usable_password() and not password_valida(self.user, password_actual):
                self.add_error("password_actual", "La contraseña actual no es correcta.")
        return datos


class DesactivarCuentaForm(forms.Form):
    confirmacion = forms.CharField(max_length=20)

    def clean_confirmacion(self):
        confirmacion = self.cleaned_data["confirmacion"].strip()
        if confirmacion != "DESACTIVAR":
            raise forms.ValidationError('Escribe "DESACTIVAR" para confirmar.')
        return confirmacion
