import re

from django import forms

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
