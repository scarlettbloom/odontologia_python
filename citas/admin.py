from django.contrib import admin

from .models import Cita, Doctor

admin.site.register((Cita, Doctor))
