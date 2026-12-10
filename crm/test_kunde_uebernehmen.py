from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from core.models import Adresse, Mandant
from crm.models import CrmBenutzerprofil, Lead
from crm.services import (
    finde_kundendubletten, lead_als_kunde_uebernehmen, lead_mit_kunde_verknuepfen,
)


def _user(name, gruppe, mandanten=(), **kw):
    user = User.objects.create_user(username=name, password='pw', **kw)
    user.groups.add(Group.objects.get(name=gruppe))
    CrmBenutzerprofil.objects.create(user=user).mandanten.set(mandanten)
    return user


def _kunde(**kw):
    daten = dict(
        adressen_type='KUNDE', name='Alt Kunde', strasse='Str 1', plz='12345',
        ort='Stadt', land='Deutschland',
    )
    daten.update(kw)
    return Adresse.objects.create(**daten)


ADRESSE = {'strasse': 'Hauptstr. 1', 'plz': '80331', 'ort': 'München', 'land': 'Deutschland'}


class KundeUebernehmenTest(TestCase):
    def setUp(self):
        self.m1 = Mandant.objects.create(name='M1', adresse='Weg 1', plz='12345', ort='Stadt')
        self.a = _user('a', 'CRM', [self.m1])
        self.b = _user('b', 'CRM', [self.m1])
        self.leitung = _user('leitung', 'CRM-Leitung', [self.m1])
        self.lead = Lead.objects.create(
            mandant=self.m1, titel='Projekt', firma='Muster GmbH', vorname='Max', nachname='Muster',
            email='Max@Muster.de', telefon='123', plz='80331', status='GEWONNEN',
            verantwortlicher=self.a,
        )
        self.url = reverse('crm:lead_kunde_uebernehmen', args=[self.lead.pk])
        self.url_verkn = reverse('crm:lead_kunde_verknuepfen', args=[self.lead.pk])

    def test_service_legt_kunden_an(self):
        adresse = lead_als_kunde_uebernehmen(self.lead, ADRESSE, self.a)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.kunde, adresse)
        self.assertEqual(adresse.adressen_type, 'KUNDE')
        self.assertEqual(adresse.name, 'Max Muster')
        self.assertEqual(adresse.firma, 'Muster GmbH')
        self.assertTrue(adresse.is_business)
        self.assertTrue(adresse.debitor_number)
        self.assertIn('Projekt', adresse.bemerkung)
        kontakt = self.lead.kontakte.get()
        self.assertEqual(kontakt.art, 'NOTIZ')
        self.assertIn(adresse.debitor_number, kontakt.notiz)

    def test_name_fallback_firma(self):
        self.lead.vorname = self.lead.nachname = ''
        self.assertEqual(lead_als_kunde_uebernehmen(self.lead, ADRESSE, self.a).name, 'Muster GmbH')

    def test_nicht_gewonnen_oder_bereits_verknuepft(self):
        self.lead.status = 'NEU'
        with self.assertRaises(ValidationError):
            lead_als_kunde_uebernehmen(self.lead, ADRESSE, self.a)
        self.lead.status = 'GEWONNEN'
        kunde = _kunde()
        lead_mit_kunde_verknuepfen(self.lead, kunde, self.a)
        with self.assertRaises(ValidationError):
            lead_als_kunde_uebernehmen(self.lead, ADRESSE, self.a)
        with self.assertRaises(ValidationError):
            lead_mit_kunde_verknuepfen(self.lead, kunde, self.a)

    def test_dubletten(self):
        mail = _kunde(name='Mail', email='max@muster.de', firma='Andere', plz='1')
        firma = _kunde(name='Firma', firma='muster gmbh', plz='80331')
        _kunde(name='Nur Firma', firma='Muster GmbH', plz='99999')
        _kunde(name='Lieferant', adressen_type='LIEFERANT', email='max@muster.de')
        self.assertEqual(set(finde_kundendubletten(self.lead)), {mail, firma})

    def test_dubletten_max_10(self):
        for i in range(12):
            _kunde(name=f'K{i}', email='max@muster.de')
        self.assertEqual(finde_kundendubletten(self.lead).count(), 10)

    def test_view_get_und_post(self):
        self.client.force_login(self.a)
        self.assertContains(self.client.get(self.url), 'kunde-uebernehmen-form')
        r = self.client.post(self.url, ADRESSE, HTTP_HX_REQUEST='true')
        self.assertEqual(r.status_code, 204)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.kunde.strasse, 'Hauptstr. 1')

    def test_pflichtfelder(self):
        self.client.force_login(self.a)
        r = self.client.post(self.url, {**ADRESSE, 'strasse': ''})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'text-danger')
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.kunde)

    def test_dublette_angeboten_und_verknuepft(self):
        kunde = _kunde(email='max@muster.de')
        self.client.force_login(self.a)
        r = self.client.get(self.url)
        self.assertContains(r, 'Mögliche vorhandene Kunden')
        self.assertContains(r, 'Mit diesem Kunden verknüpfen')
        self.assertEqual(self.client.post(self.url_verkn, {'adresse_id': kunde.pk}).status_code, 302)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.kunde, kunde)
        self.assertEqual(Adresse.objects.filter(adressen_type='KUNDE').count(), 1)

    def test_verknuepfen_nicht_dublette_400(self):
        fremd = _kunde(name='Fremd', email='x@y.de')
        self.client.force_login(self.a)
        self.assertEqual(self.client.post(self.url_verkn, {'adresse_id': fremd.pk}).status_code, 400)
        self.assertEqual(self.client.post(self.url_verkn, {'adresse_id': 'abc'}).status_code, 400)

    def test_nicht_gewonnen_400(self):
        Lead.objects.filter(pk=self.lead.pk).update(status='NEU')
        self.client.force_login(self.a)
        self.assertEqual(self.client.get(self.url).status_code, 400)
        self.assertEqual(self.client.post(self.url, ADRESSE).status_code, 400)

    def test_bereits_verknuepft_400(self):
        Lead.objects.filter(pk=self.lead.pk).update(kunde=_kunde())
        self.client.force_login(self.a)
        self.assertEqual(self.client.post(self.url, ADRESSE).status_code, 400)

    def test_kein_zugriff_404(self):
        self.client.force_login(self.b)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url_verkn, {'adresse_id': 1}).status_code, 404)

    def test_leitung_darf(self):
        self.client.force_login(self.leitung)
        self.assertEqual(self.client.post(self.url, ADRESSE).status_code, 302)

    def test_button_nur_gewonnen_ohne_kunde(self):
        self.client.force_login(self.a)
        detail = reverse('crm:lead_detail', args=[self.lead.pk])
        self.assertContains(self.client.get(detail), 'Als Kunden übernehmen')
        Lead.objects.filter(pk=self.lead.pk).update(status='QUALIFIZIERT')
        self.assertNotContains(self.client.get(detail), 'Als Kunden übernehmen')

    def test_kundenlink_nur_mit_vermietung_zugriff(self):
        kunde = _kunde()
        Lead.objects.filter(pk=self.lead.pk).update(kunde=kunde)
        detail = reverse('crm:lead_detail', args=[self.lead.pk])
        link = reverse('vermietung:kunde_detail', args=[kunde.pk])
        self.client.force_login(self.a)
        r = self.client.get(detail)
        self.assertContains(r, 'Kunde: Alt Kunde')
        self.assertNotContains(r, link)
        self.a.groups.add(Group.objects.get_or_create(name='Vermietung')[0])
        self.assertContains(self.client.get(detail), link)
