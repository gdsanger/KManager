"""django-tables2-Tabellen für das CRM."""
import django_tables2 as tables
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from crm.models import Lead

def status_badge(lead):
    return format_html(
        '<span class="badge {}">{}</span>',
        lead.status_badge_klasse, lead.get_status_display(),
    )


class LeadTable(tables.Table):
    titel = tables.Column(verbose_name='Titel')
    firma_kontakt = tables.Column(
        verbose_name='Firma / Kontakt', accessor='firma', order_by=('firma', 'nachname'),
    )
    mandant = tables.Column(verbose_name='Mandant', accessor='mandant.name', order_by='mandant__name')
    status = tables.Column(verbose_name='Status')
    wahrscheinlichkeit = tables.Column(verbose_name='Wahrsch.', attrs={'td': {'class': 'text-end'}})
    volumen = tables.Column(verbose_name='Volumen (netto)', attrs={'td': {'class': 'text-end text-nowrap'}})
    erwartetes_abschlussdatum = tables.DateColumn(
        verbose_name='Erw. Abschluss', format='d.m.Y', attrs={'td': {'class': 'text-nowrap'}},
    )
    verantwortlicher = tables.Column(
        verbose_name='Verantwortlicher', accessor='verantwortlicher.username',
        order_by='verantwortlicher__username',
    )
    letzter_kontakt = tables.DateTimeColumn(
        verbose_name='Letzter Kontakt', format='d.m.Y', attrs={'td': {'class': 'text-nowrap'}},
        default='–',
    )
    naechste_wiedervorlage = tables.Column(
        verbose_name='Nächste Wiedervorlage', empty_values=(), attrs={'td': {'class': 'text-nowrap'}},
    )
    aktualisiert_am = tables.DateTimeColumn(
        verbose_name='Zuletzt geändert', format='d.m.Y H:i', attrs={'td': {'class': 'text-nowrap'}},
    )

    class Meta:
        model = Lead
        fields = (
            'titel', 'firma_kontakt', 'mandant', 'status', 'wahrscheinlichkeit', 'volumen',
            'erwartetes_abschlussdatum', 'verantwortlicher', 'letzter_kontakt', 'naechste_wiedervorlage',
            'aktualisiert_am',
        )
        sequence = fields
        attrs = {'class': 'table table-hover align-middle'}
        order_by = ('-aktualisiert_am',)
        empty_text = 'Keine Leads gefunden.'

    def __init__(self, *args, zeige_verantwortlichen=False, **kwargs):
        if not zeige_verantwortlichen:
            kwargs['exclude'] = tuple(kwargs.get('exclude', ())) + ('verantwortlicher',)
        super().__init__(*args, **kwargs)

    def render_titel(self, record):
        return format_html('<a href="{}">{}</a>', reverse('crm:lead_detail', args=[record.pk]), record.titel)

    def render_firma_kontakt(self, record):
        kontakt = f'{record.vorname} {record.nachname}'.strip()
        if record.firma and kontakt:
            return format_html('{}<br><small class="text-muted">{}</small>', record.firma, kontakt)
        return record.firma or kontakt or '–'

    def render_status(self, record):
        return status_badge(record)

    def render_wahrscheinlichkeit(self, value):
        return f'{value} %'

    def render_volumen(self, value):
        return f'{value:,.2f} €'.replace(',', 'X').replace('.', ',').replace('X', '.')

    def render_naechste_wiedervorlage(self, record):
        datum = getattr(record, 'naechste_wiedervorlage', None)
        if datum is None:
            if record.ist_offen:
                return format_html(
                    '<i class="bi bi-exclamation-triangle text-warning" title="Keine Wiedervorlage" '
                    'aria-label="Keine Wiedervorlage"></i>'
                )
            return '–'
        klasse = 'text-danger fw-bold' if datum < timezone.localdate() else ''
        return format_html('<span class="{}">{}</span>', klasse, datum.strftime('%d.%m.%Y'))
