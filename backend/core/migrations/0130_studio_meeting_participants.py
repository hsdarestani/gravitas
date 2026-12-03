from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0129_merge_20261127_1321')]

    operations = [
        migrations.AddField(
            model_name='workspacestudiomeetingdetails',
            name='participant_ids',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
