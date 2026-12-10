from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.models import Mandant
from crm.models import CrmBenutzerprofil, Lead, LeadKontakt


def _user(name, gruppe, mandanten=()):
    user = User.objects.create_user(username=name, password='pw')
    user.groups.add(Group.objects.get(name=gruppe))
    CrmBenutzerprofil.objects.create(user=user).mandanten.set(mandanten)
    return user


class LeadKontaktTest(TestCase):
    def setUp(self):
        self.m1 = Mandant.objects.create(name='M1', adresse='Weg 1', plz='12345', ort='Stadt')
        self.a = _user('a', 'CRM', [self.m1])
        self.b = _user('b', 'CRM', [self.m1])
        self.leitung = _user('leitung', 'CRM-Leitung', [self.m1])
        self.lead_a = Lead.objects.create(mandant=self.m1, titel='Lead A', firma='FA', verantwortlicher=self.a)
        self.lead_b = Lead.objects.create(mandant=self.m1, titel='Lead B', firma='FB', verantwortlicher=self.b)
        self.kontakt = LeadKontakt.objects.create(
            lead=self.lead_a, notiz='Erstgespräch', erstellt_von=self.b,
        )

    def _daten(self, **kw):
        d = {'art': 'ANRUF', 'datum': '2026-01-05T10:30', 'betreff': 'Hallo', 'notiz': 'Text'}
        d.update(kw)
        return d

    def _url(self, name, lead, kontakt=None):
        args = [lead.pk] + ([kontakt.pk] if kontakt else [])
        return reverse(f'crm:{name}', args=args)

    def test_anlegen(self):
        self.client.force_login(self.a)
        alt = Lead.objects.get(pk=self.lead_a.pk).aktualisiert_am
        r = self.client.post(self._url('lead_kontakt_create', self.lead_a), self._daten())
        self.assertEqual(r.status_code, 200)
        k = self.lead_a.kontakte.get(betreff='Hallo')
        self.assertEqual(k.erstellt_von, self.a)
        self.assertGreater(Lead.objects.get(pk=self.lead_a.pk).aktualisiert_am, alt)

    def test_anlegen_fehler(self):
        self.client.force_login(self.a)
        r = self.client.post(self._url('lead_kontakt_create', self.lead_a), self._daten(notiz=''))
        self.assertContains(r, 'text-danger')
        self.assertEqual(self.lead_a.kontakte.count(), 1)

    def test_notiz_escaped(self):
        self.client.force_login(self.a)
        self.client.post(self._url('lead_kontakt_create', self.lead_a), self._daten(notiz='<script>x</script>'))
        r = self.client.get(reverse('crm:lead_detail', args=[self.lead_a.pk]))
        self.assertContains(r, '&lt;script&gt;x&lt;/script&gt;')
        self.assertNotContains(r, '<script>x</script>')

    def test_verlauf_absteigend(self):
        LeadKontakt.objects.create(lead=self.lead_a, notiz='Neuer', datum=timezone.now() + timedelta(days=1))
        self.assertEqual(self.lead_a.kontakte.first().notiz, 'Neuer')

    def test_404_ohne_sicht(self):
        # a sieht Lead B nicht
        self.client.force_login(self.a)
        k = LeadKontakt.objects.create(lead=self.lead_b, notiz='x', erstellt_von=self.a)
        self.assertEqual(self.client.post(self._url('lead_kontakt_create', self.lead_b), self._daten()).status_code, 404)
        self.assertEqual(self.client.get(self._url('lead_kontakt_edit', self.lead_b, k)).status_code, 404)
        self.assertEqual(self.client.post(self._url('lead_kontakt_delete', self.lead_b, k)).status_code, 404)

    def test_404_eintrag_fremder_lead(self):
        self.client.force_login(self.leitung)
        # Eintrag von Lead A über Lead B adressiert
        self.assertEqual(
            self.client.post(self._url('lead_kontakt_delete', self.lead_b, self.kontakt)).status_code, 404)

    def test_fremder_eintrag_403_fuer_crm(self):
        self.client.force_login(self.a)  # Eintrag stammt von b
        self.assertEqual(self.client.get(self._url('lead_kontakt_edit', self.lead_a, self.kontakt)).status_code, 403)
        self.assertEqual(self.client.post(self._url('lead_kontakt_edit', self.lead_a, self.kontakt),
                                          self._daten()).status_code, 403)
        self.assertEqual(self.client.post(self._url('lead_kontakt_delete', self.lead_a, self.kontakt)).status_code, 403)
        self.assertTrue(LeadKontakt.objects.filter(pk=self.kontakt.pk).exists())

    def test_leitung_darf_fremde(self):
        self.client.force_login(self.leitung)
        r = self.client.post(self._url('lead_kontakt_edit', self.lead_a, self.kontakt), self._daten(notiz='Neu'))
        self.assertEqual(r.status_code, 200)
        self.kontakt.refresh_from_db()
        self.assertEqual(self.kontakt.notiz, 'Neu')
        self.assertEqual(self.client.post(self._url('lead_kontakt_delete', self.lead_a, self.kontakt)).status_code, 200)
        self.assertFalse(LeadKontakt.objects.filter(pk=self.kontakt.pk).exists())

    def test_ersteller_darf_loeschen(self):
        eigener = LeadKontakt.objects.create(lead=self.lead_a, notiz='mein', erstellt_von=self.a)
        self.client.force_login(self.a)
        self.assertEqual(self.client.post(self._url('lead_kontakt_delete', self.lead_a, eigener)).status_code, 200)

    def test_liste_letzter_kontakt_ohne_n_plus_1(self):
        self.client.force_login(self.leitung)

        def abfragen():
            with CaptureQueriesContext(connection) as ctx:
                r = self.client.get(reverse('crm:lead_list'), {'sort': 'letzter_kontakt'})
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, 'Letzter Kontakt')
            return len(ctx)

        basis = abfragen()
        for i in range(5):
            lead = Lead.objects.create(mandant=self.m1, titel=f'L{i}', firma='F', verantwortlicher=self.a)
            LeadKontakt.objects.create(lead=lead, notiz='n')
        self.assertEqual(abfragen(), basis)

    def test_detail_zeigt_letzten_kontakt(self):
        self.client.force_login(self.a)
        r = self.client.get(reverse('crm:lead_detail', args=[self.lead_a.pk]))
        self.assertContains(r, 'Letzter Kontakt')
        self.assertContains(r, 'Kontaktverlauf')
