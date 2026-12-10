from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

from django.contrib import messages
from django.db.models import Max, Min, Q
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404, HttpResponse
from django.utils import timezone
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from django_tables2 import RequestConfig

from crm.filters import LeadFilter
from crm.forms import CrmProduktForm, DashboardFilterForm, KundeUebernehmenForm, LeadDokumentUploadForm, LeadForm, LeadKontaktForm, WiedervorlageForm
from crm.models import LEAD_STATUS, STATUS_WAHRSCHEINLICHKEIT, CrmProdukt
from crm.permissions import (
    crm_leitung_required, crm_mandanten_fuer, crm_required, get_lead_oder_404,
    leads_sichtbar_fuer, user_is_crm_leitung,
)
from crm.services.dashboard import faellige_wiedervorlagen, funnel_daten, kennzahlen
from crm.services import (
    finde_kundendubletten, lead_als_kunde_uebernehmen, lead_mit_kunde_verknuepfen,
)
from crm.tables import LeadTable
from vermietung.permissions import user_has_vermietung_access
from vermietung.models import Aktivitaet, Dokument


@crm_required
def home(request):
    """CRM-Dashboard: Sales Funnel, Kennzahlen, fällige Wiedervorlagen."""
    user = request.user
    form = DashboardFilterForm(request.GET or None, user=user)
    werte = form.gueltige_werte()
    jahr = werte['jahr'] or timezone.localdate().year

    leads = leads_sichtbar_fuer(user)
    filter_params = {}
    if werte['mandant']:
        leads = leads.filter(mandant=werte['mandant'])
        filter_params['mandant'] = werte['mandant'].pk
    if werte['verantwortlicher']:
        leads = leads.filter(verantwortlicher=werte['verantwortlicher'])
        filter_params['verantwortlicher'] = werte['verantwortlicher'].pk

    funnel = funnel_daten(leads)
    funnel_summe = {
        'anzahl': sum(z['anzahl'] for z in funnel),
        'volumen': sum((z['volumen'] for z in funnel), Decimal('0')),
        'gewichtet': sum((z['gewichtet'] for z in funnel), Decimal('0')),
    }
    lead_list_url = reverse('crm:lead_list')
    funnel_chart = {
        'labels': [z['label'] for z in funnel],
        'anzahl': [z['anzahl'] for z in funnel],
        'volumen': [str(z['volumen']) for z in funnel],
        'gewichtet': [str(z['gewichtet']) for z in funnel],
        'urls': [f"{lead_list_url}?{urlencode({**filter_params, 'status': z['status']})}" for z in funnel],
    }
    return render(request, 'crm/home.html', {
        'mandanten': crm_mandanten_fuer(user),
        'filter_form': form,
        'jahr': jahr,
        'hat_leads': leads.exists(),
        'funnel': funnel,
        'funnel_summe': funnel_summe,
        'funnel_chart': funnel_chart,
        'kennzahlen': kennzahlen(leads, jahr),
        'wiedervorlagen': list(faellige_wiedervorlagen(user, leads)),
        'heute': timezone.localdate(),
        'zuletzt_bearbeitet': leads.select_related('mandant').order_by('-aktualisiert_am', '-pk')[:5],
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


OFFENE_WV_STATUS = ['OFFEN', 'IN_BEARBEITUNG']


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
    ).annotate(
        letzter_kontakt=Max('kontakte__datum'),
        naechste_wiedervorlage=Min('wiedervorlagen__faellig_am', filter=Q(wiedervorlagen__status__in=OFFENE_WV_STATUS)),
    )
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
        'mandant', 'verantwortlicher', 'kunde',
    ).prefetch_related('produkte').annotate(
        letzter_kontakt=Max('kontakte__datum'),
    ).get(pk=lead.pk)
    return render(request, 'crm/leads/detail.html', {
        'lead': lead,
        'status_choices': LEAD_STATUS,
        'hat_vermietung_zugriff': user_has_vermietung_access(request.user),
        'aktiver_tab': 'uebersicht',
        'darf_loeschen': _darf_loeschen(request.user, lead),
        **_kontakt_context(request.user, lead),
        **_wiedervorlage_context(lead),
        **_dokument_context(request.user, lead),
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
        'hat_vermietung_zugriff': user_has_vermietung_access(request.user),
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
# Kunde übernehmen
# ---------------------------------------------------------------------------

def _lead_fuer_kundenuebernahme(user, pk):
    """Lead laden (404, falls nicht sichtbar); nur Verantwortlicher bzw. Leitung darf übernehmen."""
    lead = get_lead_oder_404(user, pk)
    if not _darf_loeschen(user, lead):
        raise PermissionDenied
    return lead


def _kunde_modal(request, lead, form, fehler=None):
    return render(request, 'crm/leads/partials/_kunde_uebernehmen.html', {
        'lead': lead,
        'form': form,
        'dubletten': finde_kundendubletten(lead),
        'fehler': fehler,
    })


def _kunde_erfolg(request, lead, text):
    messages.success(request, text)
    ziel = reverse('crm:lead_detail', args=[lead.pk])
    if request.headers.get('HX-Request'):
        response = HttpResponse(status=204)
        response['HX-Redirect'] = ziel
        return response
    return redirect(ziel)


@crm_required
def lead_kunde_uebernehmen(request, pk):
    """GET: Modal mit vorbelegter Anschrift; POST: Kunde anlegen und verknüpfen."""
    lead = _lead_fuer_kundenuebernahme(request.user, pk)
    if lead.status != 'GEWONNEN' or lead.kunde_id:
        return HttpResponse('Lead kann nicht als Kunde übernommen werden.', status=400)
    if request.method != 'POST':
        form = KundeUebernehmenForm(initial={
            'strasse': lead.strasse, 'plz': lead.plz, 'ort': lead.ort, 'land': lead.land,
        })
        return _kunde_modal(request, lead, form)
    form = KundeUebernehmenForm(request.POST)
    if not form.is_valid():
        return _kunde_modal(request, lead, form)
    try:
        adresse = lead_als_kunde_uebernehmen(lead, form.cleaned_data, request.user)
    except ValidationError as exc:
        return _kunde_modal(request, lead, form, fehler=_fehlertext(exc))
    return _kunde_erfolg(
        request, lead, f'Kunde {adresse.full_name()} (Debitor {adresse.debitor_number}) wurde angelegt.',
    )


@crm_required
@require_POST
def lead_kunde_verknuepfen(request, pk):
    """Lead mit einem vorhandenen Kunden aus den Dublettentreffern verknüpfen."""
    lead = _lead_fuer_kundenuebernahme(request.user, pk)
    if lead.status != 'GEWONNEN' or lead.kunde_id:
        return HttpResponse('Lead kann nicht mit einem Kunden verknüpft werden.', status=400)
    try:
        adresse_id = int(request.POST.get('adresse_id', ''))
    except ValueError:
        return HttpResponse('Ungültiger Kunde.', status=400)
    adresse = finde_kundendubletten(lead).filter(pk=adresse_id).first()
    if adresse is None:
        return HttpResponse('Ungültiger Kunde.', status=400)
    try:
        lead_mit_kunde_verknuepfen(lead, adresse, request.user)
    except ValidationError as exc:
        return HttpResponse(_fehlertext(exc), status=400)
    return _kunde_erfolg(request, lead, f'Lead mit Kunde {adresse.full_name()} verknüpft.')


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


# ---------------------------------------------------------------------------
# Wiedervorlagen (vermietung.Aktivitaet mit Lead-Kontext)
# ---------------------------------------------------------------------------

def _markiere_faelligkeit(wiedervorlagen):
    heute = timezone.localdate()
    for wv in wiedervorlagen:
        offen = wv.status in OFFENE_WV_STATUS
        wv.ueberfaellig = offen and wv.faellig_am is not None and wv.faellig_am < heute
        wv.heute_faellig = offen and wv.faellig_am == heute
    return wiedervorlagen


def _wiedervorlage_context(lead, form=None, bearbeiten=None, oob=False):
    alle = list(lead.wiedervorlagen.select_related('assigned_user').order_by('faellig_am', 'pk'))
    _markiere_faelligkeit(alle)
    offene = [wv for wv in alle if wv.status in OFFENE_WV_STATUS]
    abgeschlossen = [wv for wv in alle if wv.status not in OFFENE_WV_STATUS]
    return {
        'lead': lead,
        'wv_offene': offene,
        'wv_abgeschlossen': abgeschlossen,
        'wv_form': form,
        'wv_bearbeiten': bearbeiten,
        'wv_oob': oob,
    }


def _render_wiedervorlagen(request, lead, **kwargs):
    return render(
        request, 'crm/leads/partials/_wiedervorlagen.html',
        _wiedervorlage_context(lead, oob=True, **kwargs),
    )


def _lead_und_wiedervorlage(request, pk, wv_pk):
    lead = get_lead_oder_404(request.user, pk)
    return lead, get_object_or_404(lead.wiedervorlagen, pk=wv_pk)


@crm_required
def wiedervorlage_create(request, pk):
    lead = get_lead_oder_404(request.user, pk)
    if request.method == 'POST':
        form = WiedervorlageForm(request.POST, lead=lead, user=request.user)
        if form.is_valid():
            form.save()
            return _render_wiedervorlagen(request, lead)
    else:
        form = WiedervorlageForm(lead=lead, user=request.user)
    return _render_wiedervorlagen(request, lead, form=form)


@crm_required
def wiedervorlage_edit(request, pk, wv_pk):
    lead, wv = _lead_und_wiedervorlage(request, pk, wv_pk)
    if request.method == 'POST':
        form = WiedervorlageForm(request.POST, instance=wv, lead=lead, user=request.user)
        if form.is_valid():
            form.save()
            return _render_wiedervorlagen(request, lead)
    else:
        form = WiedervorlageForm(instance=wv, lead=lead, user=request.user)
    return _render_wiedervorlagen(request, lead, form=form, bearbeiten=wv)


@crm_required
@require_POST
def wiedervorlage_erledigt(request, pk, wv_pk):
    lead, wv = _lead_und_wiedervorlage(request, pk, wv_pk)
    wv.status = 'ERLEDIGT'
    wv.save()
    if request.POST.get('von') == 'liste':
        # "Meine Wiedervorlagen": Zeile wird per HTMX entfernt.
        return HttpResponse('')
    return _render_wiedervorlagen(request, lead)


@crm_required
@require_POST
def wiedervorlage_delete(request, pk, wv_pk):
    lead, wv = _lead_und_wiedervorlage(request, pk, wv_pk)
    wv.delete()
    return _render_wiedervorlagen(request, lead)


@crm_required
def wiedervorlage_list(request):
    """Offene Wiedervorlagen des Benutzers, gruppiert nach Fälligkeit."""
    ist_leitung = user_is_crm_leitung(request.user)
    alle_benutzer = ist_leitung and request.GET.get('zustaendig') == 'alle'
    wiedervorlagen = Aktivitaet.objects.filter(
        lead__in=leads_sichtbar_fuer(request.user),
        status__in=OFFENE_WV_STATUS,
    ).select_related('lead', 'lead__mandant', 'assigned_user').order_by('faellig_am', 'pk')
    if not alle_benutzer:
        wiedervorlagen = wiedervorlagen.filter(assigned_user=request.user)

    heute = timezone.localdate()
    bis = heute + timedelta(days=7)
    gruppen = [
        {'titel': 'Überfällig', 'klasse': 'text-danger', 'eintraege': []},
        {'titel': 'Heute', 'klasse': 'text-warning', 'eintraege': []},
        {'titel': 'Nächste 7 Tage', 'klasse': '', 'eintraege': []},
        {'titel': 'Später', 'klasse': 'text-muted', 'eintraege': []},
    ]
    for wv in wiedervorlagen:
        if wv.faellig_am is None or wv.faellig_am > bis:
            index = 3
        elif wv.faellig_am < heute:
            index = 0
        elif wv.faellig_am == heute:
            index = 1
        else:
            index = 2
        gruppen[index]['eintraege'].append(wv)

    return render(request, 'crm/wiedervorlagen/list.html', {
        'gruppen': gruppen,
        'gesamt': sum(len(g['eintraege']) for g in gruppen),
        'ist_leitung': ist_leitung,
        'alle_benutzer': alle_benutzer,
    })


# ---------------------------------------------------------------------------
# Dokumente (vermietung.Dokument mit Lead-Bezug)
# ---------------------------------------------------------------------------

VORSCHAU_MIME_TYPES = ('application/pdf', 'image/png', 'image/jpeg', 'image/gif', 'image/webp')


def _darf_dokument_loeschen(user, lead, dokument):
    return (
        user_is_crm_leitung(user)
        or lead.verantwortlicher_id == user.id
        or (dokument.uploaded_by_id is not None and dokument.uploaded_by_id == user.id)
    )


def _dokument_context(user, lead, form=None, oob=False):
    dokumente = list(lead.dokumente.select_related('uploaded_by').order_by('-uploaded_at', '-pk'))
    for d in dokumente:
        d.darf_loeschen = _darf_dokument_loeschen(user, lead, d)
        d.vorschau_moeglich = d.mime_type in VORSCHAU_MIME_TYPES
    return {
        'lead': lead,
        'dokumente': dokumente,
        'dokument_form': form or LeadDokumentUploadForm(),
        'dokument_oob': oob,
    }


def _render_dokumente(request, lead, **kwargs):
    return render(
        request, 'crm/leads/partials/_dokumente.html',
        _dokument_context(request.user, lead, oob=True, **kwargs),
    )


def _eindeutiger_dateiname(lead_pk, name):
    """Liefert einen Dateinamen, der unter dem Zielpfad noch nicht existiert (name_1.pdf, ...)."""
    root = Path(settings.VERMIETUNG_DOCUMENTS_ROOT)

    def frei(kandidat):
        pfad = Dokument.generate_storage_path('lead', lead_pk, kandidat)
        return not (root / pfad).exists() and not Dokument.objects.filter(storage_path=pfad).exists()

    if frei(name):
        return name
    stamm, endung = Path(name).stem, Path(name).suffix
    zaehler = 1
    while not frei(f'{stamm}_{zaehler}{endung}'):
        zaehler += 1
    return f'{stamm}_{zaehler}{endung}'


def _fehlertext(exc):
    return ' '.join(exc.messages) if isinstance(exc, ValidationError) else str(exc)


@crm_required
@require_POST
def lead_dokument_upload(request, pk):
    lead = get_lead_oder_404(request.user, pk)
    form = LeadDokumentUploadForm(request.POST, request.FILES)
    # Dateien nicht über das Formular validieren, damit eine Datei den Rest nicht blockiert:
    # Das Formular prüft Pflichtfeld und Anzahl, Typ/Größe prüft Dokument je Datei.
    if not form.is_valid():
        for fehler in form.errors.values():
            for text in fehler:
                messages.error(request, text)
        return _render_or_redirect(request, lead)

    anzahl = 0
    for datei in form.cleaned_data['dateien']:
        original = datei.name
        try:
            datei.name = _eindeutiger_dateiname(lead.pk, original)
            storage_path, mime_type = Dokument.save_uploaded_file(datei, 'lead', lead.pk)
            try:
                Dokument.objects.create(
                    lead=lead,
                    original_filename=original,
                    storage_path=storage_path,
                    file_size=datei.size,
                    mime_type=mime_type,
                    uploaded_by=request.user,
                    beschreibung=form.cleaned_data['beschreibung'],
                )
            except Exception:
                (Path(settings.VERMIETUNG_DOCUMENTS_ROOT) / storage_path).unlink(missing_ok=True)
                raise
            anzahl += 1
        except (ValidationError, OSError) as exc:
            messages.error(request, f'„{original}“ wurde nicht hochgeladen: {_fehlertext(exc)}')

    if anzahl:
        lead.save(update_fields=['aktualisiert_am'])
        messages.success(
            request, '1 Dokument hochgeladen' if anzahl == 1 else f'{anzahl} Dokumente hochgeladen',
        )
    return _render_or_redirect(request, lead)


def _render_or_redirect(request, lead):
    if request.headers.get('HX-Request'):
        return _render_dokumente(request, lead)
    return redirect(f"{reverse('crm:lead_detail', args=[lead.pk])}#dokumente")


@crm_required
@require_POST
def lead_dokument_delete(request, pk, dokument_pk):
    lead = get_lead_oder_404(request.user, pk)
    dokument = get_object_or_404(lead.dokumente, pk=dokument_pk)
    if not _darf_dokument_loeschen(request.user, lead, dokument):
        raise PermissionDenied
    dokument.delete()
    messages.success(request, 'Dokument gelöscht.')
    return _render_or_redirect(request, lead)


def _dokument_antwort(request, pk, dokument_pk, inline):
    lead = get_lead_oder_404(request.user, pk)
    dokument = get_object_or_404(lead.dokumente, pk=dokument_pk)
    if inline and dokument.mime_type not in VORSCHAU_MIME_TYPES:
        raise Http404('Für diesen Dateityp gibt es keine Vorschau.')
    pfad = dokument.get_absolute_path()
    if not pfad.exists():
        raise Http404('Datei wurde nicht gefunden im Filesystem.')
    return FileResponse(
        pfad.open('rb'),
        content_type=dokument.mime_type,
        as_attachment=not inline,
        filename=dokument.original_filename,
    )


@crm_required
def lead_dokument_download(request, pk, dokument_pk):
    return _dokument_antwort(request, pk, dokument_pk, inline=False)


@crm_required
def lead_dokument_vorschau(request, pk, dokument_pk):
    return _dokument_antwort(request, pk, dokument_pk, inline=True)
