from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from core.models import Mandant
from crm.forms import LeadForm
from crm.models import CrmBenutzerprofil, CrmProdukt, Lead


def _mandant(name):
    return Mandant.objects.create(name=name, adresse='Weg 1', plz='12345', ort='Stadt')


def _user(name, gruppe, mandanten=()):
    user = User.objects.create_user(username=name, password='pw')
    user.groups.add(Group.objects.get(name=gruppe))
    CrmBenutzerprofil.objects.create(user=user).mandanten.set(mandanten)
    return user


class LeadViewTest(TestCase):
    def setUp(self):
        self.m1, self.m2 = _mandant('M1'), _mandant('M2')
        self.a = _user('a', 'CRM', [self.m1])
        self.b = _user('b', 'CRM', [self.m1])
        self.leitung = _user('leitung', 'CRM-Leitung', [self.m1])
        self.lead_a = Lead.objects.create(mandant=self.m1, titel='Lead A', firma='FA', verantwortlicher=self.a)
        self.lead_b = Lead.objects.create(mandant=self.m1, titel='Lead B', firma='FB', verantwortlicher=self.b)
        self.lead_x = Lead.objects.create(mandant=self.m2, titel='Lead X', firma='FX', verantwortlicher=self.a)
        self.produkt1 = CrmProdukt.objects.create(mandant=self.m1, name='P1')
        self.produkt2 = CrmProdukt.objects.create(mandant=self.m2, name='P2')

    def _post_daten(self, **kw):
        daten = {'mandant': self.m1.pk, 'titel': 'Neu', 'status': 'NEU', 'firma': 'Firma', 'land': 'Deutschland',
                 'volumen': '100'}
        daten.update(kw)
        return daten

    def test_liste_normaler_benutzer(self):
        self.client.force_login(self.a)
        r = self.client.get(reverse('crm:lead_list'))
        self.assertContains(r, 'Lead A')
        self.assertNotContains(r, 'Lead B')
        self.assertNotContains(r, 'Lead X')
        self.assertNotContains(r, 'Verantwortlicher')

    def test_liste_leitung(self):
        self.client.force_login(self.leitung)
        r = self.client.get(reverse('crm:lead_list'))
        self.assertContains(r, 'Lead A')
        self.assertContains(r, 'Lead B')
        self.assertNotContains(r, 'Lead X')
        self.assertContains(r, 'Verantwortlicher')

    def test_liste_standard_nur_offene(self):
        Lead.objects.create(mandant=self.m1, titel='Fertig', firma='F', status='GEWONNEN', verantwortlicher=self.a)
        self.client.force_login(self.a)
        self.assertNotContains(self.client.get(reverse('crm:lead_list')), 'Fertig')
        self.assertContains(self.client.get(reverse('crm:lead_list'), {'status': ''}), 'Fertig')

    def test_liste_ohne_n_plus_1(self):
        self.client.force_login(self.leitung)
        with self.assertNumQueries(self._queries_liste()):
            self.client.get(reverse('crm:lead_list'))
        for i in range(5):
            Lead.objects.create(mandant=self.m1, titel=f'N{i}', firma='F', verantwortlicher=self.b)
        with self.assertNumQueries(self._queries_liste()):
            self.client.get(reverse('crm:lead_list'))

    def _queries_liste(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as ctx:
            self.client.get(reverse('crm:lead_list'))
        return len(ctx)

    def test_fremde_leads_404(self):
        self.client.force_login(self.a)
        for name in ('lead_detail', 'lead_edit', 'lead_status', 'lead_delete'):
            url = reverse(f'crm:{name}', args=[self.lead_b.pk])
            if name in ('lead_status', 'lead_delete'):
                r = self.client.post(url, {'status': 'ANGEBOT'})
            else:
                r = self.client.get(url)
            self.assertEqual(r.status_code, 404, name)
        self.assertEqual(self.client.get(reverse('crm:lead_detail', args=[self.lead_x.pk])).status_code, 404)
        self.assertTrue(Lead.objects.filter(pk=self.lead_b.pk).exists())

    def test_leitung_fremder_mandant_404(self):
        self.client.force_login(self.leitung)
        self.assertEqual(self.client.get(reverse('crm:lead_detail', args=[self.lead_x.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('crm:lead_detail', args=[self.lead_b.pk])).status_code, 200)

    def test_anlegen_setzt_verantwortlichen_und_ignoriert_manipulation(self):
        self.client.force_login(self.a)
        r = self.client.post(reverse('crm:lead_create'), self._post_daten(verantwortlicher=self.b.pk, produkte=[self.produkt1.pk]))
        self.assertEqual(r.status_code, 302)
        lead = Lead.objects.get(titel='Neu')
        self.assertEqual(lead.verantwortlicher, self.a)
        self.assertEqual(lead.erstellt_von, self.a)
        self.assertEqual(lead.wahrscheinlichkeit, 10)
        self.assertEqual(list(lead.produkte.all()), [self.produkt1])

    def test_bearbeiten_aendert_verantwortlichen_nicht(self):
        self.client.force_login(self.a)
        self.client.post(reverse('crm:lead_edit', args=[self.lead_a.pk]),
                         self._post_daten(titel='Geändert', verantwortlicher=self.b.pk))
        self.lead_a.refresh_from_db()
        self.assertEqual(self.lead_a.titel, 'Geändert')
        self.assertEqual(self.lead_a.verantwortlicher, self.a)

    def test_leitung_waehlt_verantwortlichen(self):
        self.client.force_login(self.leitung)
        self.client.post(reverse('crm:lead_create'), self._post_daten(verantwortlicher=self.b.pk))
        self.assertEqual(Lead.objects.get(titel='Neu').verantwortlicher, self.b)

    def test_leitung_verantwortlicher_ohne_zugriff_abgelehnt(self):
        fremd = _user('fremd', 'CRM', [self.m2])
        self.client.force_login(self.leitung)
        self.client.post(reverse('crm:lead_create'), self._post_daten(verantwortlicher=fremd.pk))
        self.assertFalse(Lead.objects.filter(titel='Neu').exists())

    def test_fremdes_produkt_abgelehnt(self):
        self.client.force_login(self.a)
        r = self.client.post(reverse('crm:lead_create'), self._post_daten(produkte=[self.produkt2.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Lead.objects.filter(titel='Neu').exists())

    def test_fremder_mandant_abgelehnt(self):
        self.client.force_login(self.a)
        self.client.post(reverse('crm:lead_create'), self._post_daten(mandant=self.m2.pk))
        self.assertFalse(Lead.objects.filter(titel='Neu').exists())

    def test_ohne_firma_und_nachname(self):
        self.client.force_login(self.a)
        r = self.client.post(reverse('crm:lead_create'), self._post_daten(firma=''))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Lead.objects.filter(titel='Neu').exists())

    def test_verloren_braucht_verlustgrund(self):
        self.client.force_login(self.a)
        self.client.post(reverse('crm:lead_create'), self._post_daten(status='VERLOREN'))
        self.assertFalse(Lead.objects.filter(titel='Neu').exists())
        self.client.post(reverse('crm:lead_create'), self._post_daten(status='VERLOREN', verlustgrund='Preis'))
        self.assertEqual(Lead.objects.get(titel='Neu').wahrscheinlichkeit, 0)

    def test_inaktives_produkt_bleibt_bei_bearbeitung_sichtbar(self):
        inaktiv = CrmProdukt.objects.create(mandant=self.m1, name='Alt', aktiv=False)
        andere = CrmProdukt.objects.create(mandant=self.m1, name='Andere', aktiv=False)
        self.lead_a.produkte.add(inaktiv)
        form = LeadForm(instance=self.lead_a, user=self.a)
        qs = form.fields['produkte'].queryset
        self.assertIn(inaktiv, qs)
        self.assertNotIn(andere, qs)

    def test_statuswechsel_htmx(self):
        self.client.force_login(self.a)
        r = self.client.post(reverse('crm:lead_status', args=[self.lead_a.pk]), {'status': 'ANGEBOT'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'id="lead-kopf"')
        self.lead_a.refresh_from_db()
        self.assertEqual((self.lead_a.status, self.lead_a.wahrscheinlichkeit), ('ANGEBOT', 60))

    def test_statuswechsel_verloren_braucht_grund(self):
        self.client.force_login(self.a)
        url = reverse('crm:lead_status', args=[self.lead_a.pk])
        self.client.post(url, {'status': 'VERLOREN'})
        self.lead_a.refresh_from_db()
        self.assertEqual(self.lead_a.status, 'NEU')
        self.client.post(url, {'status': 'VERLOREN', 'verlustgrund': 'Zu teuer'})
        self.lead_a.refresh_from_db()
        self.assertEqual((self.lead_a.status, self.lead_a.verlustgrund), ('VERLOREN', 'Zu teuer'))

    def test_loeschen(self):
        self.client.force_login(self.a)
        r = self.client.post(reverse('crm:lead_delete', args=[self.lead_a.pk]))
        self.assertRedirects(r, reverse('crm:lead_list'))
        self.assertFalse(Lead.objects.filter(pk=self.lead_a.pk).exists())

    def test_loeschen_nur_post(self):
        self.client.force_login(self.a)
        self.assertEqual(self.client.get(reverse('crm:lead_delete', args=[self.lead_a.pk])).status_code, 405)

    def test_detail_und_formular_rendern(self):
        self.client.force_login(self.a)
        self.assertContains(self.client.get(reverse('crm:lead_detail', args=[self.lead_a.pk])), 'nav-tabs')
        self.assertContains(self.client.get(reverse('crm:lead_create')), 'status-wahrscheinlichkeit')
        self.assertContains(self.client.get(reverse('crm:lead_edit', args=[self.lead_a.pk])), 'Lead A')

    def test_produkt_mit_lead_nicht_loeschbar(self):
        self.lead_a.produkte.add(self.produkt1)
        self.client.force_login(self.leitung)
        r = self.client.post(reverse('crm:produkt_delete', args=[self.produkt1.pk]), follow=True)
        self.assertTrue(CrmProdukt.objects.filter(pk=self.produkt1.pk).exists())
        self.assertContains(r, 'kann nur deaktiviert werden')
