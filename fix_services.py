content = open("citas/services.py", "r", encoding="utf-8").read()
content = content.replace("from .models import Cita, EstadoCita", "from .models import Cita, EstadoCita, Doctor")
content = content.replace("return Cita.objects.select_related(\"cliente__usuario\", \"servicio\")", "return Cita.objects.select_related(\"cliente__usuario\", \"servicio\", \"doctor\")")
with open("citas/services.py", "w", encoding="utf-8") as f:
    f.write(content)
print("Done step 1")
