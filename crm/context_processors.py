from crm.permissions import ist_reiner_crm_benutzer, user_has_crm_access, user_is_crm_leitung


def crm_navigation(request):
    user = getattr(request, 'user', None)
    if user is None:
        return {'crm_zugriff': False, 'nur_crm': False, 'crm_leitung': False}
    return {
        'crm_zugriff': user_has_crm_access(user),
        'nur_crm': ist_reiner_crm_benutzer(user),
        'crm_leitung': user_is_crm_leitung(user),
    }
