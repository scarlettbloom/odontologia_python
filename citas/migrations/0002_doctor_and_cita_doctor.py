import django.db.models.deletion
from django.db import migrations, models


def asignar_doctor_historico(apps, schema_editor):
    Doctor = apps.get_model("citas", "Doctor")
    Cita = apps.get_model("citas", "Cita")
    manager = Cita.objects.using(schema_editor.connection.alias)
    doctor_manager = Doctor.objects.using(schema_editor.connection.alias)
    citas_sin_doctor = manager.filter(doctor__isnull=True)
    if citas_sin_doctor.exists():
        doctor, _ = doctor_manager.get_or_create(
            email="doctor-historico@local.invalid",
            defaults={
                "nombre": "Doctor",
                "apellido": "histórico (sin asignar)",
                "activo": False,
            },
        )
        citas_sin_doctor.update(doctor_id=doctor.pk)


class Migration(migrations.Migration):
    dependencies = [
        ("citas", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Doctor",
            fields=[
                ("id_doctor", models.AutoField(db_column="iddoctor", primary_key=True, serialize=False)),
                ("nombre", models.CharField(max_length=100)),
                ("apellido", models.CharField(max_length=100)),
                ("email", models.EmailField(max_length=255, unique=True)),
                ("telefono", models.CharField(blank=True, max_length=20, null=True)),
                ("especialidad", models.CharField(blank=True, max_length=100, null=True)),
                ("numero_colegiado", models.CharField(blank=True, max_length=50, null=True, unique=True)),
                ("activo", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True, null=True)),
            ],
            options={"db_table": "doctor", "ordering": ["apellido", "nombre"]},
        ),
        migrations.AddField(
            model_name="cita",
            name="doctor",
            field=models.ForeignKey(
                db_column="iddoctor", null=True, on_delete=django.db.models.deletion.PROTECT,
                to="citas.doctor",
            ),
        ),
        migrations.RunPython(asignar_doctor_historico, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="cita",
            name="doctor",
            field=models.ForeignKey(
                db_column="iddoctor", on_delete=django.db.models.deletion.PROTECT, to="citas.doctor",
            ),
        ),
    ]
