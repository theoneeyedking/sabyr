from django.db import migrations, models


class Migration(migrations.Migration):
    """Только добавляет необязательный столбец: код золотого тега golden-1 продолжает работать с этой базой."""

    dependencies = [("stage", "0004_stage_view_sound")]
    operations = [
        migrations.AddField(model_name="demosession", name="call_ended_at",
                            field=models.DateTimeField(blank=True, null=True)),
    ]
