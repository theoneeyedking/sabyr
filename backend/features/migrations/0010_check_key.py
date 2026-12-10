import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('bank', '0001_initial'),
        ('features', '0009_heartbeat'),
    ]

    operations = [
        migrations.CreateModel(
            name='CheckKey',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('key', models.CharField(max_length=64)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('client', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='check_keys', to='bank.client', db_constraint=False)),
                ('transfer', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='check_key', to='bank.transfer', db_constraint=False)),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('client', 'key'), name='check_key_once_per_client')],
            },
        ),
    ]
