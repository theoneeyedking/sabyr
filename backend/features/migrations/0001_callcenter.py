import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [("stage", "0005_call_ended_at")]
    operations = [
        migrations.CreateModel(
            name="CallCenterStatus",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("bank_calling", models.BooleanField(default=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("stage", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                               related_name="callcenter", to="stage.stage")),
            ],
        ),
    ]
