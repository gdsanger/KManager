from django.conf import settings
from django.db import models


class CrmBenutzerprofil(models.Model):
    """Mandantenzuweisung eines Benutzers für das CRM."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='crm_profil',
        verbose_name='Benutzer',
    )
    mandanten = models.ManyToManyField(
        'core.Mandant',
        blank=True,
        related_name='crm_benutzerprofile',
        verbose_name='Mandanten',
    )
    erstellt_am = models.DateTimeField(auto_now_add=True, verbose_name='Erstellt am')
    aktualisiert_am = models.DateTimeField(auto_now=True, verbose_name='Aktualisiert am')

    class Meta:
        verbose_name = 'CRM-Benutzerprofil'
        verbose_name_plural = 'CRM-Benutzerprofile'

    def __str__(self):
        return self.user.get_username()
