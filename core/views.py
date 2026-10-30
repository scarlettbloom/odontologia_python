from django.shortcuts import render


def pagina(plantilla):
    def vista(request):
        return render(request, plantilla)

    return vista


def error_403(request, exception=None):
    return render(request, "error/403.html", status=403)
