from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0154_idea_bank_bidirectional_sync')]
    operations = [
        migrations.AddField(
            model_name='workspaceprofile', name='studio_calendars',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
