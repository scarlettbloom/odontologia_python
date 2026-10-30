from django.contrib import admin

from .models import Cliente, Usuario

admin.site.register(Usuario)
admin.site.register(Cliente)
