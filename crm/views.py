from django.contrib import messages
from django.db.models import Max
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from django_tables2 import RequestConfig

from crm.filters import LeadFilter
from crm.forms import CrmProduktForm, LeadForm, LeadKontaktForm
from crm.models import LEAD_STATUS, STATUS_WAHRSCHEINLICHKEIT, CrmProdukt
from crm.permissions import (
    crm_leitung_required, crm_mandanten_fuer, crm_required, get_lead_oder_404,
    leads_sichtbar_fuer, user_is_crm_leitung,
)
from crm.tables import LeadTable


@crm_required
def home(request):
    """CRM-Startseite (Platzhalter-Dashboard)."""
    return render(request, 'crm/home.html', {
        'mandanten': crm_mandanten_fuer(request.user),
    })


@crm_leitung_required
def produkt_list(request):
    """Liste der Produkte/Dienstleistungen der eigenen Mandanten."""
    mandanten = crm_mandanten_fuer(request.user)
    produkte = CrmProdukt.objects.filter(mandant__in=mandanten).select_related('mandant')

    mandant_id = request.GET.get('mandant', '')
    if mandant_id.isdigit():
        produkte = produkte.filter(mandant_id=int(mandant_id))
    suche = request.GET.get('q', '').strip()
    if suche:
        produkte = produkte.filter(name__icontains=suche)
    # Standard: nur aktive; beim Absenden des Filters steuert die Checkbox.
    nur_aktive = request.GET.get('nur_aktive', '' if request.GET else '1') == '1'
    if nur_aktive:
        produkte = produkte.filter(aktiv=True)

    return render(request, 'crm/produkte/list.html', {
        'produkte': produkte,
        'mandanten': mandanten,
        'mandant_id': mandant_id,
        'suche': suche,
        'nur_aktive': nur_aktive,
    })


def _produkt_form(request, instance=None):
    form = CrmProduktForm(request.POST or None, instance=instance, user=request.user)
    if request.method == 'POST' and form.is_valid():
        produkt = form.save()
        messages.success(request, f'Produkt „{produkt.name}“ wurde gespeichert.')
        return redirect('crm:produkt_list')
    return render(request, 'crm/produkte/form.html', {'form': form, 'produkt': instance})


@crm_leitung_required
def produkt_create(request):
    return _produkt_form(request)


def _eigenes_produkt(request, pk):
    return get_object_or_404(
        CrmProdukt.objects.filter(mandant__in=crm_mandanten_fuer(request.user)), pk=pk,
    )


@crm_leitung_required
def produkt_edit(request, pk):
    return _produkt_form(request, _eigenes_produkt(request, pk))


@crm_leitung_required
@require_POST
def produkt_delete(request, pk):
    produkt = _eigenes_produkt(request, pk)
    name = produkt.name
    if produkt.leads.exists():
        messages.error(request, 'Produkt wird in Leads verwendet und kann nur deaktiviert werden.')
        return redirect('crm:produkt_list')
    produkt.delete()
    messages.success(request, f'Produkt „{name}“ wurde gelöscht.')
    return redirect('crm:produkt_list')


# ---------------------------------------------------------------------------
# Leads
# ---------------------------------------------------------------------------

def _darf_loeschen(user, lead):
    return user_is_crm_leitung(user) or lead.verantwortlicher_id == user.id


@crm_required
def lead_list(request):
    """Lead-Liste mit Filter; Basis ist immer die Sichtbarkeit des Benutzers."""
    basis = leads_sichtbar_fuer(request.user).select_related(
        'mandant', 'verantwortlicher',
    ).annotate(letzter_kontakt=Max('kontakte__datum'))
    filterset = LeadFilter(request.GET, queryset=basis, request=request)
    table = LeadTable(
        filterset.qs, zeige_verantwortlichen=user_is_crm_leitung(request.user),
    )
    RequestConfig(request, paginate={'per_page': 25}).configure(table)
    return render(request, 'crm/leads/list.html', {'filter': filterset, 'table': table})


@crm_required
def lead_create(request):
    form = LeadForm(request.POST or None, user=request.user)
    if request.method == 'POST' and form.is_valid():
        lead = form.save()
        messages.success(request, f'Lead „{lead.titel}“ wurde angelegt.')
        return redirect('crm:lead_detail', pk=lead.pk)
    return render(request, 'crm/leads/form.html', _form_context(form, None))


@crm_required
def lead_edit(request, pk):
    lead = get_lead_oder_404(request.user, pk)
    form = LeadForm(request.POST or None, instance=lead, user=request.user)
    if request.method == 'POST' and form.is_valid():
        lead = form.save()
        messages.success(request, f'Lead „{lead.titel}“ wurde gespeichert.')
        return redirect('crm:lead_detail', pk=lead.pk)
    return render(request, 'crm/leads/form.html', _form_context(form, lead))


def _form_context(form, lead):
    return {
        'form': form,
        'lead': lead,
        'status_wahrscheinlichkeit': STATUS_WAHRSCHEINLICHKEIT,
    }


@crm_required
def lead_detail(request, pk):
    lead = get_lead_oder_404(request.user, pk)
    lead = leads_sichtbar_fuer(request.user).select_related(
        'mandant', 'verantwortlicher',
    ).prefetch_related('produkte').annotate(
        letzter_kontakt=Max('kontakte__datum'),
    ).get(pk=lead.pk)
    return render(request, 'crm/leads/detail.html', {
        'lead': lead,
        'status_choices': LEAD_STATUS,
        'aktiver_tab': 'uebersicht',
        'darf_loeschen': _darf_loeschen(request.user, lead),
        **_kontakt_context(request.user, lead),
    })


@crm_required
@require_POST
def lead_status(request, pk):
    """Schnell-Statuswechsel (HTMX); rendert den Kopfbereich neu."""
    lead = get_lead_oder_404(request.user, pk)
    neu = request.POST.get('status', '')
    fehler = None
    if neu not in dict(LEAD_STATUS):
        fehler = 'Ungültiger Status.'
    elif neu == 'VERLOREN' and not request.POST.get('verlustgrund', '').strip():
        fehler = 'Bei Status „Verloren“ ist ein Verlustgrund erforderlich.'
    if fehler is None and neu != lead.status:
        lead.status = neu
        # Standard-Wahrscheinlichkeit des neuen Status übernehmen.
        lead.wahrscheinlichkeit = STATUS_WAHRSCHEINLICHKEIT[neu]
        if neu == 'VERLOREN':
            lead.verlustgrund = request.POST['verlustgrund'].strip()
        lead.save()
    return render(request, 'crm/leads/partials/_kopf.html', {
        'lead': lead,
        'status_choices': LEAD_STATUS,
        'fehler': fehler,
    })


@crm_required
@require_POST
def lead_delete(request, pk):
    lead = get_lead_oder_404(request.user, pk)
    if not _darf_loeschen(request.user, lead):
        raise PermissionDenied
    titel = lead.titel
    lead.delete()
    messages.success(request, f'Lead „{titel}“ wurde gelöscht.')
    return redirect('crm:lead_list')


# ---------------------------------------------------------------------------
# Kontaktverlauf
# ---------------------------------------------------------------------------

def _darf_kontakt_aendern(user, kontakt):
    return user_is_crm_leitung(user) or (
        kontakt.erstellt_von_id is not None and kontakt.erstellt_von_id == user.id
    )


def _kontakt_context(user, lead, form=None, bearbeiten=None, oob=False):
    kontakte = list(lead.kontakte.select_related('erstellt_von'))
    for k in kontakte:
        k.darf_aendern = _darf_kontakt_aendern(user, k)
    return {
        'lead': lead,
        'kontakte': kontakte,
        'kontakt_form': form or LeadKontaktForm(),
        'bearbeiten': bearbeiten,
        'oob': oob,
    }


def _render_kontaktverlauf(request, lead, **kwargs):
    return render(
        request, 'crm/leads/partials/_kontaktverlauf.html',
        _kontakt_context(request.user, lead, oob=True, **kwargs),
    )


@crm_required
@require_POST
def lead_kontakt_create(request, pk):
    lead = get_lead_oder_404(request.user, pk)
    form = LeadKontaktForm(request.POST)
    if form.is_valid():
        kontakt = form.save(commit=False)
        kontakt.lead = lead
        kontakt.erstellt_von = request.user
        kontakt.save()
        lead.save(update_fields=['aktualisiert_am'])
        form = None
    return _render_kontaktverlauf(request, lead, form=form)


def _lead_und_kontakt(request, pk, kontakt_pk):
    lead = get_lead_oder_404(request.user, pk)
    kontakt = get_object_or_404(lead.kontakte, pk=kontakt_pk)
    if not _darf_kontakt_aendern(request.user, kontakt):
        raise PermissionDenied
    return lead, kontakt


@crm_required
def lead_kontakt_edit(request, pk, kontakt_pk):
    lead, kontakt = _lead_und_kontakt(request, pk, kontakt_pk)
    if request.method == 'POST':
        form = LeadKontaktForm(request.POST, instance=kontakt)
        if form.is_valid():
            form.save()
            return _render_kontaktverlauf(request, lead)
    else:
        form = LeadKontaktForm(instance=kontakt)
    return _render_kontaktverlauf(request, lead, form=form, bearbeiten=kontakt)


@crm_required
@require_POST
def lead_kontakt_delete(request, pk, kontakt_pk):
    lead, kontakt = _lead_und_kontakt(request, pk, kontakt_pk)
    kontakt.delete()
    return _render_kontaktverlauf(request, lead)
