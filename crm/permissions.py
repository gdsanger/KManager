"""
Permission checks for the CRM area.

Access is granted to superusers and members of the groups
"CRM" and "CRM-Leitung".
"""

from django.contrib.auth.decorators import user_passes_test
from django.contrib.auth.mixins import UserPassesTestMixin

from core.models import Mandant

CRM_GROUP = 'CRM'
CRM_LEITUNG_GROUP = 'CRM-Leitung'


def _hat_gruppe(user, *namen):
    # Unsaved User-Objekte (z. B. in Tests) haben keine Gruppen.
    if user.pk is None:
        return False
    return user.groups.filter(name__in=namen).exists()


def user_has_crm_access(user):
    """True für Superuser sowie Mitglieder von CRM bzw. CRM-Leitung."""
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return _hat_gruppe(user, CRM_GROUP, CRM_LEITUNG_GROUP)


def user_is_crm_leitung(user):
    """True für Superuser sowie Mitglieder von CRM-Leitung."""
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return _hat_gruppe(user, CRM_LEITUNG_GROUP)


def crm_mandanten_fuer(user):
    """Mandanten, auf die der Benutzer im CRM zugreifen darf."""
    if not user.is_authenticated:
        return Mandant.objects.none()
    if user.is_superuser:
        return Mandant.objects.all()
    try:
        profil = user.crm_profil
    except Exception:  # RelatedObjectDoesNotExist
        return Mandant.objects.none()
    return profil.mandanten.all()


def ist_reiner_crm_benutzer(user):
    """
    True, wenn der Benutzer ausschließlich CRM-Gruppen angehört und weder
    Superuser noch Staff ist.
    """
    if not user.is_authenticated or user.is_superuser or user.is_staff:
        return False
    if user.pk is None:
        return False
    gruppen = set(user.groups.values_list('name', flat=True))
    return bool(gruppen) and gruppen <= {CRM_GROUP, CRM_LEITUNG_GROUP}


def crm_required(function=None):
    """Decorator für Views, die CRM-Zugriff erfordern."""
    actual_decorator = user_passes_test(
        user_has_crm_access,
        login_url=None,
        redirect_field_name='next',
    )
    if function:
        return actual_decorator(function)
    return actual_decorator


def crm_leitung_required(function=None):
    """Decorator für Views, die CRM-Leitung erfordern."""
    actual_decorator = user_passes_test(
        user_is_crm_leitung,
        login_url=None,
        redirect_field_name='next',
    )
    if function:
        return actual_decorator(function)
    return actual_decorator


class CrmAccessMixin(UserPassesTestMixin):
    """Mixin für Class-Based Views, die CRM-Zugriff erfordern."""
    permission_denied_message = "Sie haben keine Berechtigung für den CRM-Bereich."

    def test_func(self):
        return user_has_crm_access(self.request.user)
