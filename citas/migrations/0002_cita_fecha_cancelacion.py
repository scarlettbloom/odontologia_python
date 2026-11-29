from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("citas", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="cita",
            name="fecha_cancelacion",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
