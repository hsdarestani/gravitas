from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0139_workspace_studio_workflow_review')]

    operations = [
        migrations.AddField(
            model_name='operatingtask',
            name='studio_labels',
            field=models.JSONField(blank=True, default=list, db_default=models.Value([], output_field=models.JSONField())),
        ),
        migrations.AddField(
            model_name='workspacestudiopreferences',
            name='my_work_columns',
            field=models.JSONField(blank=True, default=list, db_default=models.Value([], output_field=models.JSONField())),
        ),
    ]
