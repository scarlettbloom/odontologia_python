from django.db import migrations, models


def vincular_servicios_existentes(apps, schema_editor):
    Doctor = apps.get_model("citas", "Doctor")
    Servicio = apps.get_model("servicios", "Servicio")
    alias = schema_editor.connection.alias
    through = Doctor.servicios.through
    for doctor in Doctor.objects.using(alias).all():
        especialidad = (doctor.especialidad or "").strip()
        if especialidad:
            servicio = Servicio.objects.using(alias).filter(nombre__iexact=especialidad).first()
            if servicio:
                through.objects.using(alias).get_or_create(doctor_id=doctor.pk, servicio_id=servicio.pk)


class Migration(migrations.Migration):
    dependencies = [
        ("citas", "0003_merge_20261130_1529"),
        ("servicios", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="doctor",
            name="servicios",
            field=models.ManyToManyField(blank=True, related_name="doctores", to="servicios.servicio"),
        ),
        migrations.RunPython(vincular_servicios_existentes, migrations.RunPython.noop),
        migrations.RemoveField(model_name="doctor", name="especialidad"),
        migrations.RemoveField(model_name="doctor", name="numero_colegiado"),
        migrations.AddField(
            model_name="doctor",
            name="rethus",
            field=models.CharField(blank=True, max_length=50, null=True, unique=True),
        ),
    ]
