from django.shortcuts import render

from crm.permissions import crm_mandanten_fuer, crm_required


@crm_required
def home(request):
    """CRM-Startseite (Platzhalter-Dashboard)."""
    return render(request, 'crm/home.html', {
        'mandanten': crm_mandanten_fuer(request.user),
    })
