"""Auswertungen für das CRM-Dashboard (Sales Funnel, Kennzahlen, Wiedervorlagen)."""

from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from crm.models import LEAD_STATUS, OFFENE_STATUS
from vermietung.models import Aktivitaet

NULL = Decimal('0')
_GELD = DecimalField(max_digits=20, decimal_places=4)
# Volumen * Wahrscheinlichkeit / 100 – komplett als Decimal, ohne Float.
_GEWICHTET = ExpressionWrapper(
    F('volumen') * F('wahrscheinlichkeit') / Value(Decimal('100')), output_field=_GELD,
)
_STATUS_LABEL = dict(LEAD_STATUS)


def _summe(ausdruck, bedingung=None):
    """Summe mit 0 statt NULL; optional nur über Zeilen, die die Bedingung erfüllen."""
    summe = Sum(ausdruck, filter=bedingung, output_field=_GELD)
    return Coalesce(summe, Value(NULL, output_field=_GELD), output_field=_GELD)


def funnel_daten(leads):
    """Je offenem Status Anzahl, Volumen und gewichtetes Volumen (eine Abfrage)."""
    zeilen = {
        z['status']: z
        for z in leads.filter(status__in=OFFENE_STATUS).order_by().values('status').annotate(
            anzahl=Count('pk'), volumen_summe=_summe('volumen'), gewichtet_summe=_summe(_GEWICHTET),
        )
    }
    daten = []
    for status in OFFENE_STATUS:
        z = zeilen.get(status)
        daten.append({
            'status': status,
            'label': _STATUS_LABEL.get(status, status),
            'anzahl': z['anzahl'] if z else 0,
            'volumen': Decimal(z['volumen_summe']) if z else NULL,
            'gewichtet': Decimal(z['gewichtet_summe']) if z else NULL,
        })
    return daten


def kennzahlen(leads, jahr):
    """Pipeline-, Abschluss- und Monatskennzahlen (eine Abfrage)."""
    heute = timezone.localdate()
    offen = Q(status__in=OFFENE_STATUS)
    gewonnen = Q(status='GEWONNEN', abgeschlossen_am__year=jahr)
    verloren = Q(status='VERLOREN', abgeschlossen_am__year=jahr)
    monat = offen & Q(
        erwartetes_abschlussdatum__year=heute.year, erwartetes_abschlussdatum__month=heute.month,
    )
    z = leads.order_by().aggregate(
        offen_anzahl=Count('pk', filter=offen),
        pipeline_volumen=_summe('volumen', offen),
        pipeline_gewichtet=_summe(_GEWICHTET, offen),
        gewonnen_anzahl=Count('pk', filter=gewonnen),
        gewonnen_volumen=_summe('volumen', gewonnen),
        verloren_anzahl=Count('pk', filter=verloren),
        monat_anzahl=Count('pk', filter=monat),
        monat_volumen=_summe('volumen', monat),
    )
    abschluesse = z['gewonnen_anzahl'] + z['verloren_anzahl']
    quote = (
        (Decimal(z['gewonnen_anzahl']) * 100 / abschluesse).quantize(Decimal('0.1'))
        if abschluesse else None
    )
    return {
        'jahr': jahr,
        'offene_leads': z['offen_anzahl'],
        'pipeline_volumen': Decimal(z['pipeline_volumen']),
        'pipeline_gewichtet': Decimal(z['pipeline_gewichtet']),
        'gewonnen_anzahl': z['gewonnen_anzahl'],
        'gewonnen_volumen': Decimal(z['gewonnen_volumen']),
        'verloren_anzahl': z['verloren_anzahl'],
        'abschlussquote': quote,
        'erwartet_monat_anzahl': z['monat_anzahl'],
        'erwartet_monat_volumen': Decimal(z['monat_volumen']),
    }


def faellige_wiedervorlagen(user, leads, limit=10):
    """Offene Wiedervorlagen, fällig in den nächsten 7 Tagen oder überfällig."""
    from crm.permissions import user_is_crm_leitung

    grenze = timezone.localdate() + timedelta(days=7)
    qs = Aktivitaet.objects.filter(
        lead__in=leads, status__in=['OFFEN', 'IN_BEARBEITUNG'], faellig_am__lte=grenze,
    )
    if not user_is_crm_leitung(user):
        qs = qs.filter(assigned_user=user)
    return qs.select_related('lead', 'assigned_user').order_by('faellig_am', 'pk')[:limit]
