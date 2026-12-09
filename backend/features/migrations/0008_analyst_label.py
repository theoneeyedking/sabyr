import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('bank', '0001_initial'),
        ('features', '0007_safe'),
    ]

    operations = [
        migrations.CreateModel(
            name='AnalystLabel',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('label', models.CharField(max_length=16)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('transfer', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='analyst_label', to='bank.transfer')),
            ],
        ),
    ]
