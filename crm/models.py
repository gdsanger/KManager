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


class CrmProduktQuerySet(models.QuerySet):
    def aktiv_fuer_mandant(self, mandant):
        """Aktive Produkte/Dienstleistungen eines Mandanten."""
        return self.filter(mandant=mandant, aktiv=True)


class CrmProdukt(models.Model):
    """Einfaches, mandantenbezogenes Produkt bzw. eine Dienstleistung im CRM."""

    mandant = models.ForeignKey(
        'core.Mandant',
        on_delete=models.PROTECT,
        related_name='crm_produkte',
        verbose_name='Mandant',
    )
    name = models.CharField(max_length=200, verbose_name='Name')
    beschreibung = models.TextField(blank=True, verbose_name='Beschreibung')
    richtpreis = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        verbose_name='Richtpreis (netto)',
    )
    aktiv = models.BooleanField(default=True, verbose_name='Aktiv')
    erstellt_am = models.DateTimeField(auto_now_add=True, verbose_name='Erstellt am')
    aktualisiert_am = models.DateTimeField(auto_now=True, verbose_name='Aktualisiert am')

    objects = CrmProduktQuerySet.as_manager()

    class Meta:
        verbose_name = 'Produkt/Dienstleistung'
        verbose_name_plural = 'Produkte/Dienstleistungen'
        ordering = ['mandant__name', 'name']
        constraints = [
            models.UniqueConstraint(
                fields=['mandant', 'name'],
                name='crm_produkt_unique_name_je_mandant',
            ),
        ]

    def __str__(self):
        return self.name
