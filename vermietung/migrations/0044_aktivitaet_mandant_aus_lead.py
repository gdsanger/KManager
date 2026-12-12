from django.db import migrations


def mandant_aus_lead(apps, schema_editor):
    """Setzt Aktivitaet.mandant für Wiedervorlagen auf den Mandanten des Leads."""
    Aktivitaet = apps.get_model('vermietung', 'Aktivitaet')
    for akt in Aktivitaet.objects.filter(lead__isnull=False).select_related('lead'):
        if akt.mandant_id != akt.lead.mandant_id:
            Aktivitaet.objects.filter(pk=akt.pk).update(mandant_id=akt.lead.mandant_id)


class Migration(migrations.Migration):

    dependencies = [
        ('vermietung', '0043_aktivitaet_mandant_daten'),
    ]

    operations = [
        migrations.RunPython(mandant_aus_lead, reverse_code=migrations.RunPython.noop),
    ]
