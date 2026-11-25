from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('pilotage', '0004_workflow_description_alter_workflow_code'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='workflowstep',
            options={'ordering': ['number']},
        ),
    ]
