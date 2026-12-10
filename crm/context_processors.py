from crm.permissions import ist_reiner_crm_benutzer, user_has_crm_access


def crm_navigation(request):
    user = getattr(request, 'user', None)
    if user is None:
        return {'crm_zugriff': False, 'nur_crm': False}
    return {
        'crm_zugriff': user_has_crm_access(user),
        'nur_crm': ist_reiner_crm_benutzer(user),
    }
