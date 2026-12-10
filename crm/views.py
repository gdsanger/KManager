from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from crm.forms import CrmProduktForm
from crm.models import CrmProdukt
from crm.permissions import crm_leitung_required, crm_mandanten_fuer, crm_required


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
    produkt.delete()
    messages.success(request, f'Produkt „{name}“ wurde gelöscht.')
    return redirect('crm:produkt_list')
