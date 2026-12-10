from django.conf import settings
from django.http import HttpResponseForbidden
from django.shortcuts import redirect

from crm.permissions import ist_reiner_crm_benutzer

ERLAUBTE_PRAEFIXE = (
    '/crm/',
    '/login/',
    '/logout/',
    '/password-reset/',
    '/reset/',
    '/profile/',
)


class NurCrmZugriffMiddleware:
    """Sperrt für reine CRM-Benutzer alle Bereiche außerhalb des CRM."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user is not None and ist_reiner_crm_benutzer(user):
            erlaubt = ERLAUBTE_PRAEFIXE + (settings.STATIC_URL,)
            if not request.path.startswith(erlaubt):
                if request.headers.get('HX-Request'):
                    return HttpResponseForbidden()
                return redirect('crm:home')
        return self.get_response(request)
