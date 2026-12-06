from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('planning', '0018_pace_alerts'),
    ]

    operations = [
        migrations.AddField(
            model_name='plannedworkout',
            name='free_run',
            field=models.BooleanField(default=False),
        ),
    ]
