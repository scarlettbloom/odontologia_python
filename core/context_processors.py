from django.conf import settings


def contacto(request):
    return {"CONTACTO": settings.CONTACTO}
