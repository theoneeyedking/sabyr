from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("stage", "0002_device_signals")]

    operations = [
        migrations.AddField(model_name="stage", name="public_url",
                            field=models.CharField(blank=True, default="", max_length=200)),
    ]
