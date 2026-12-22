from django.db import migrations,models

class Migration(migrations.Migration):
    dependencies=[('closing','0002_ledger_guards')]
    operations=[
        migrations.RemoveConstraint(model_name='statement',name='unique_statement_file'),
        migrations.AddConstraint(model_name='statement',constraint=models.UniqueConstraint(fields=['account','start','end','digest'],name='unique_statement_file')),
    ]
