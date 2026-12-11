from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('core', '0140_studio_my_work')]

    operations = [
        migrations.AddField(
            model_name='operatingtaskchecklistitem', name=name,
            field=models.ForeignKey(
                to=settings.AUTH_USER_MODEL, null=True, blank=True, related_name='+',
                on_delete=django.db.models.deletion.SET_NULL,
            ),
        )
        for name in ('assigned_to', 'completed_by', 'edited_by')
    ] + [
        migrations.AddField(
            model_name='operatingtaskchecklistitem', name='edited_at',
            field=models.DateTimeField(null=True, blank=True),
        ),
    ]
