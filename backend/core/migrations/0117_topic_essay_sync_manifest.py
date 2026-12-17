from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0116_pulsar_production_budget'),
    ]

    operations = [
        migrations.AddField(
            model_name='topicesessaypublication',
            name='asset_manifest',
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name='topicesessaypublication',
            name='sync_checked_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='topicesessaypublication',
            name='sync_error',
            field=models.TextField(blank=True, default=''),
        ),
        migrations.AddField(
            model_name='topicesessayversion',
            name='asset_manifest',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
