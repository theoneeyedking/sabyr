from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("stage", "0003_stage_public_url")]

    operations = [
        migrations.AddField(model_name="stage", name="view", field=models.CharField(default="scene", max_length=8)),
        migrations.AddField(model_name="stage", name="sound", field=models.BooleanField(default=True)),
    ]
