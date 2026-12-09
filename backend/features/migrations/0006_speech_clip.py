import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('assistant', '0001_initial'),
        ('features', '0005_scam_report'),
    ]

    operations = [
        migrations.CreateModel(
            name='SpeechClip',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('lang', models.CharField(max_length=2)),
                ('mime', models.CharField(max_length=32)),
                ('audio', models.BinaryField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('message', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='speech', to='assistant.assistantmessage')),
            ],
        ),
    ]
