from django.db import migrations


def mandant_befuellen(apps, schema_editor):
    """Befüllt Aktivitaet.mandant für Bestandsdaten (nur wo mandant NULL)."""
    Aktivitaet = apps.get_model('vermietung', 'Aktivitaet')
    Mandant = apps.get_model('core', 'Mandant')

    # 1. Mandant aus dem Vertrag
    for akt in Aktivitaet.objects.filter(
        mandant__isnull=True, vertrag__mandant__isnull=False
    ).select_related('vertrag'):
        Aktivitaet.objects.filter(pk=akt.pk).update(mandant_id=akt.vertrag.mandant_id)

    # 2. Mandant aus dem Mietobjekt
    for akt in Aktivitaet.objects.filter(
        mandant__isnull=True, mietobjekt__mandant__isnull=False
    ).select_related('mietobjekt'):
        Aktivitaet.objects.filter(pk=akt.pk).update(mandant_id=akt.mietobjekt.mandant_id)

    # 3. Genau ein Mandant in der DB -> für alle übrigen
    mandanten = list(Mandant.objects.values_list('pk', flat=True)[:2])
    if len(mandanten) == 1:
        Aktivitaet.objects.filter(mandant__isnull=True).update(mandant_id=mandanten[0])


class Migration(migrations.Migration):

    dependencies = [
        ('vermietung', '0042_aktivitaet_mandant'),
    ]

    operations = [
        migrations.RunPython(mandant_befuellen, reverse_code=migrations.RunPython.noop),
    ]
