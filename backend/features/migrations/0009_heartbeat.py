from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('features', '0008_analyst_label'),
    ]

    operations = [
        migrations.CreateModel(
            name='Heartbeat',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=32, unique=True)),
                ('detail', models.JSONField(default=dict)),
                ('at', models.DateTimeField(auto_now=True)),
            ],
        ),
    ]
