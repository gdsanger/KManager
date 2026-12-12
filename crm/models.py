from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from core.models import ANREDEN

LEAD_STATUS = [
    ('NEU', 'Neu'), ('KONTAKTIERT', 'Kontaktiert'), ('QUALIFIZIERT', 'Qualifiziert'),
    ('ANGEBOT', 'Angebot'), ('VERHANDLUNG', 'Verhandlung'),
    ('GEWONNEN', 'Gewonnen'), ('VERLOREN', 'Verloren'),
]
STATUS_WAHRSCHEINLICHKEIT = {
    'NEU': 10, 'KONTAKTIERT': 20, 'QUALIFIZIERT': 40,
    'ANGEBOT': 60, 'VERHANDLUNG': 80, 'GEWONNEN': 100, 'VERLOREN': 0,
}
OFFENE_STATUS = ['NEU', 'KONTAKTIERT', 'QUALIFIZIERT', 'ANGEBOT', 'VERHANDLUNG']
STATUS_BADGES = {
    'NEU': 'bg-secondary',
    'KONTAKTIERT': 'bg-info text-dark',
    'QUALIFIZIERT': 'bg-primary',
    'ANGEBOT': 'bg-warning text-dark',
    'VERHANDLUNG': 'bg-warning text-dark',
    'GEWONNEN': 'bg-success',
    'VERLOREN': 'bg-danger',
}
ABGESCHLOSSENE_STATUS = ['GEWONNEN', 'VERLOREN']
LEAD_QUELLEN = [
    ('WEBSITE', 'Website'), ('EMPFEHLUNG', 'Empfehlung'), ('MESSE', 'Messe/Veranstaltung'),
    ('TELEFON', 'Telefonische Anfrage'), ('KALTAKQUISE', 'Kaltakquise'),
    ('BESTANDSKUNDE', 'Bestandskunde'), ('SONSTIGES', 'Sonstiges'),
]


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


class Lead(models.Model):
    """Interessent / Verkaufschance im CRM (immer genau einem Mandanten zugeordnet)."""

    mandant = models.ForeignKey(
        'core.Mandant', on_delete=models.PROTECT,
        related_name='crm_leads', verbose_name='Mandant',
    )
    titel = models.CharField(max_length=200, verbose_name='Titel')

    firma = models.CharField(max_length=200, blank=True, verbose_name='Firma')
    anrede = models.CharField(max_length=10, choices=ANREDEN, blank=True, verbose_name='Anrede')
    vorname = models.CharField(max_length=100, blank=True, verbose_name='Vorname')
    nachname = models.CharField(max_length=100, blank=True, verbose_name='Nachname')
    position = models.CharField(max_length=100, blank=True, verbose_name='Position')
    email = models.EmailField(blank=True, verbose_name='E-Mail')
    telefon = models.CharField(max_length=50, blank=True, verbose_name='Telefon')
    mobil = models.CharField(max_length=50, blank=True, verbose_name='Mobil')
    website = models.URLField(blank=True, verbose_name='Website')

    strasse = models.CharField(max_length=200, blank=True, verbose_name='Straße')
    plz = models.CharField(max_length=10, blank=True, verbose_name='PLZ')
    ort = models.CharField(max_length=100, blank=True, verbose_name='Ort')
    land = models.CharField(max_length=100, default='Deutschland', blank=True, verbose_name='Land')

    quelle = models.CharField(max_length=20, choices=LEAD_QUELLEN, blank=True, verbose_name='Quelle')
    status = models.CharField(max_length=20, choices=LEAD_STATUS, default='NEU', verbose_name='Status')
    wahrscheinlichkeit = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name='Abschlusswahrscheinlichkeit (%)',
    )
    volumen = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        validators=[MinValueValidator(0)],
        verbose_name='Auftragsvolumen (netto)',
    )
    erwartetes_abschlussdatum = models.DateField(
        null=True, blank=True, verbose_name='Erwartetes Abschlussdatum',
    )
    abgeschlossen_am = models.DateField(
        null=True, blank=True, editable=False, verbose_name='Abgeschlossen am',
    )
    verlustgrund = models.TextField(blank=True, verbose_name='Verlustgrund')
    beschreibung = models.TextField(blank=True, verbose_name='Beschreibung')
    produkte = models.ManyToManyField(
        CrmProdukt, blank=True, related_name='leads', verbose_name='Produkte/Dienstleistungen',
    )

    verantwortlicher = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='crm_leads', verbose_name='Verantwortlicher',
    )
    erstellt_von = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Erstellt von',
    )
    erstellt_am = models.DateTimeField(auto_now_add=True, verbose_name='Erstellt am')
    kunde = models.ForeignKey(
        'core.Adresse', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='crm_leads', limit_choices_to={'adressen_type': 'KUNDE'},
        verbose_name='Kunde',
    )
    aktualisiert_am = models.DateTimeField(auto_now=True, verbose_name='Aktualisiert am')

    class Meta:
        verbose_name = 'Lead'
        verbose_name_plural = 'Leads'
        ordering = ['-aktualisiert_am']
        indexes = [
            models.Index(fields=['mandant'], name='crm_lead_mandant_idx'),
            models.Index(fields=['status'], name='crm_lead_status_idx'),
            models.Index(fields=['verantwortlicher'], name='crm_lead_verantw_idx'),
        ]

    def __str__(self):
        zusatz = self.firma or self.kontakt_name()
        return f'{self.titel} ({zusatz})' if zusatz else self.titel

    def kontakt_name(self):
        """Vorname + Nachname, sonst Firma."""
        name = f'{self.vorname} {self.nachname}'.strip()
        return name or self.firma

    @property
    def gewichtetes_volumen(self):
        return (self.volumen or Decimal('0')) * (self.wahrscheinlichkeit or 0) / 100

    @property
    def status_badge_klasse(self):
        return STATUS_BADGES.get(self.status, 'bg-secondary')

    @property
    def ist_offen(self):
        return self.status in OFFENE_STATUS

    def clean(self):
        super().clean()
        fehler = {}
        if not (self.firma or '').strip() and not (self.nachname or '').strip():
            fehler['firma'] = 'Bitte mindestens Firma oder Nachname angeben.'
        if self.status == 'VERLOREN' and not (self.verlustgrund or '').strip():
            fehler['verlustgrund'] = 'Bei Status „Verloren“ ist ein Verlustgrund erforderlich.'
        if fehler:
            raise ValidationError(fehler)

    def save(self, *args, **kwargs):
        alter_status = None
        alter_mandant_id = None
        if self.pk:
            alt = Lead.objects.filter(pk=self.pk).values_list('status', 'mandant_id').first()
            if alt:
                alter_status, alter_mandant_id = alt
        if self.status == 'GEWONNEN':
            self.wahrscheinlichkeit = 100
        elif self.status == 'VERLOREN':
            self.wahrscheinlichkeit = 0
        elif self.wahrscheinlichkeit is None:
            self.wahrscheinlichkeit = STATUS_WAHRSCHEINLICHKEIT.get(self.status, 0)

        if self.status in ABGESCHLOSSENE_STATUS:
            if alter_status != self.status or self.abgeschlossen_am is None:
                self.abgeschlossen_am = timezone.localdate()
        else:
            self.abgeschlossen_am = None
        super().save(*args, **kwargs)
        if alter_mandant_id is not None and alter_mandant_id != self.mandant_id:
            # update(): bewusst ohne save()/Signale (keine Mails)
            self.wiedervorlagen.update(mandant_id=self.mandant_id)


KONTAKT_ARTEN = [
    ('ANRUF', 'Anruf'), ('EMAIL', 'E-Mail'), ('TERMIN', 'Termin/Besuch'),
    ('NOTIZ', 'Notiz'), ('SONSTIGES', 'Sonstiges'),
]

KONTAKT_ART_ICONS = {
    'ANRUF': 'bi-telephone',
    'EMAIL': 'bi-envelope',
    'TERMIN': 'bi-calendar-event',
    'NOTIZ': 'bi-sticky',
    'SONSTIGES': 'bi-three-dots',
}


class LeadKontakt(models.Model):
    """Eintrag im Kontaktverlauf eines Leads (Anruf, E-Mail, Termin, Notiz)."""

    lead = models.ForeignKey(
        Lead, on_delete=models.CASCADE, related_name='kontakte', verbose_name='Lead',
    )
    datum = models.DateTimeField(default=timezone.now, verbose_name='Zeitpunkt')
    art = models.CharField(max_length=20, choices=KONTAKT_ARTEN, default='ANRUF', verbose_name='Art')
    betreff = models.CharField(max_length=200, blank=True, verbose_name='Betreff')
    notiz = models.TextField(verbose_name='Notiz')
    erstellt_von = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Erstellt von',
    )
    erstellt_am = models.DateTimeField(auto_now_add=True, verbose_name='Erstellt am')
    aktualisiert_am = models.DateTimeField(auto_now=True, verbose_name='Aktualisiert am')

    class Meta:
        verbose_name = 'Lead-Kontakt'
        verbose_name_plural = 'Lead-Kontakte'
        ordering = ['-datum']
        indexes = [models.Index(fields=['lead', '-datum'], name='crm_leadkontakt_lead_datum')]

    def __str__(self):
        return f'{self.get_art_display()} {self.datum:%d.%m.%Y} – {self.lead_id}'

    @property
    def icon(self):
        return KONTAKT_ART_ICONS.get(self.art, 'bi-chat-left-text')
