"""Services des CRM-Moduls: Übernahme gewonnener Leads als Kunde."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.models import Adresse

from crm.models import LeadKontakt

MAX_DUBLETTEN = 10


def finde_kundendubletten(lead):
    """Kunden mit gleicher E-Mail oder gleicher Firma und PLZ (max. 10 Treffer)."""
    bedingung = Q()
    if lead.email:
        bedingung |= Q(email__iexact=lead.email)
    if lead.firma and lead.plz:
        bedingung |= Q(firma__iexact=lead.firma, plz=lead.plz)
    if not bedingung:
        return Adresse.objects.none()
    ids = list(
        Adresse.objects.filter(adressen_type='KUNDE').filter(bedingung)
        .order_by('name').values_list('pk', flat=True)[:MAX_DUBLETTEN]
    )
    return Adresse.objects.filter(pk__in=ids).order_by('name')


def _pruefe_uebernahme(lead):
    if lead.status != 'GEWONNEN':
        raise ValidationError('Nur gewonnene Leads können als Kunde übernommen werden.')
    if lead.kunde_id:
        raise ValidationError('Der Lead ist bereits mit einem Kunden verknüpft.')


def lead_als_kunde_uebernehmen(lead, daten, user):
    """Legt aus dem Lead eine Kunden-Adresse an und verknüpft sie mit dem Lead."""
    _pruefe_uebernahme(lead)
    name = f'{lead.vorname} {lead.nachname}'.strip() or lead.firma
    with transaction.atomic():
        adresse = Adresse.objects.create(
            adressen_type='KUNDE',
            firma=lead.firma,
            anrede=lead.anrede,
            name=name,
            strasse=daten['strasse'],
            plz=daten['plz'],
            ort=daten['ort'],
            land=daten['land'],
            telefon=lead.telefon,
            mobil=lead.mobil,
            email=lead.email,
            is_business=bool(lead.firma),
            bemerkung=(
                f'Übernommen aus CRM-Lead „{lead.titel}“ '
                f'(Mandant {lead.mandant.name}) am {timezone.localdate():%d.%m.%Y}'
            ),
        )
        lead.kunde = adresse
        lead.save()
        LeadKontakt.objects.create(
            lead=lead, art='NOTIZ', betreff='Als Kunde übernommen',
            notiz=f'Debitorennummer: {adresse.debitor_number}', erstellt_von=user,
        )
    return adresse


def lead_mit_kunde_verknuepfen(lead, adresse, user):
    """Verknüpft den Lead mit einem vorhandenen Kunden (Dublettenfall)."""
    _pruefe_uebernahme(lead)
    if adresse.adressen_type != 'KUNDE':
        raise ValidationError('Es kann nur ein Kunde verknüpft werden.')
    lead.kunde = adresse
    lead.save()
    return lead
