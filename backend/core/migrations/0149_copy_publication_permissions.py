from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('core', '0148_studio_v9')]
    operations = [
        migrations.AlterModelOptions(name='releasechange', options={'permissions': [
            ('publish_staging_copy', 'Can publish website copy on staging'),
            ('publish_production_copy', 'Can publish website copy on production'),
            ('author_release_change', 'Can author release proposals'),
            ('review_release_change', 'Can review release proposals'),
            ('rehearse_release_change', 'Can publish to the isolated release rehearsal target'),
        ]}),
    ]
