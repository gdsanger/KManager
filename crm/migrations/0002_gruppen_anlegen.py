from django.db import migrations

GRUPPEN = ['CRM', 'CRM-Leitung']


def gruppen_anlegen(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    for name in GRUPPEN:
        Group.objects.get_or_create(name=name)


class Migration(migrations.Migration):

    dependencies = [
        ('crm', '0001_initial'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(gruppen_anlegen, migrations.RunPython.noop),
    ]
