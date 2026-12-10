from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from core.models import Mandant
from crm.forms import CrmProduktForm
from crm.models import CrmBenutzerprofil, CrmProdukt


def _mandant(name):
    return Mandant.objects.create(name=name, adresse='Weg 1', plz='12345', ort='Stadt')


def _user(name, gruppe, mandanten=()):
    user = User.objects.create_user(username=name, password='pw')
    user.groups.add(Group.objects.get(name=gruppe))
    CrmBenutzerprofil.objects.create(user=user).mandanten.set(mandanten)
    return user


class ProduktTest(TestCase):
    def setUp(self):
        self.m1 = _mandant('M1')
        self.m2 = _mandant('M2')
        self.leitung = _user('leitung', 'CRM-Leitung', [self.m1])
        self.normal = _user('normal', 'CRM', [self.m1])
        self.p1 = CrmProdukt.objects.create(mandant=self.m1, name='Eigen')
        self.p2 = CrmProdukt.objects.create(mandant=self.m2, name='Fremd')

    def test_liste_nur_eigene(self):
        self.client.force_login(self.leitung)
        r = self.client.get(reverse('crm:produkt_list'))
        self.assertContains(r, 'Eigen')
        self.assertNotContains(r, 'Fremd')

    def test_liste_nur_aktive_standard(self):
        CrmProdukt.objects.create(mandant=self.m1, name='Alt', aktiv=False)
        self.client.force_login(self.leitung)
        self.assertNotContains(self.client.get(reverse('crm:produkt_list')), 'Alt')
        r = self.client.get(reverse('crm:produkt_list'), {'q': ''})
        self.assertContains(r, 'Alt')

    def test_fremdes_produkt_404(self):
        self.client.force_login(self.leitung)
        self.assertEqual(self.client.get(reverse('crm:produkt_edit', args=[self.p2.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('crm:produkt_delete', args=[self.p2.pk])).status_code, 404)
        self.assertTrue(CrmProdukt.objects.filter(pk=self.p2.pk).exists())

    def test_normaler_benutzer_kein_zugriff(self):
        self.client.force_login(self.normal)
        self.assertNotEqual(self.client.get(reverse('crm:produkt_list')).status_code, 200)
        self.assertNotEqual(self.client.get(reverse('crm:produkt_create')).status_code, 200)
        r = self.client.get(reverse('crm:home'))
        self.assertNotContains(r, reverse('crm:produkt_list'))

    def test_sidebar_fuer_leitung(self):
        self.client.force_login(self.leitung)
        self.assertContains(self.client.get(reverse('crm:home')), reverse('crm:produkt_list'))

    def test_mandantenfeld_nur_eigene_und_vorausgewaehlt(self):
        form = CrmProduktForm(user=self.leitung)
        self.assertEqual(list(form.fields['mandant'].queryset), [self.m1])
        self.assertEqual(form.fields['mandant'].initial, self.m1.pk)

    def test_fremder_mandant_im_formular_ungueltig(self):
        form = CrmProduktForm({'mandant': self.m2.pk, 'name': 'X', 'aktiv': True}, user=self.leitung)
        self.assertFalse(form.is_valid())
        self.assertIn('mandant', form.errors)

    def test_doppelter_name_formularfehler(self):
        self.client.force_login(self.leitung)
        r = self.client.post(reverse('crm:produkt_create'), {'mandant': self.m1.pk, 'name': 'Eigen', 'aktiv': 'on'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('name', r.context['form'].errors)

    def test_anlegen_bearbeiten_loeschen(self):
        self.client.force_login(self.leitung)
        self.client.post(reverse('crm:produkt_create'),
                         {'mandant': self.m1.pk, 'name': 'Neu', 'richtpreis': '9.50', 'aktiv': 'on'})
        p = CrmProdukt.objects.get(name='Neu')
        self.client.post(reverse('crm:produkt_edit', args=[p.pk]), {'mandant': self.m1.pk, 'name': 'Neu'})
        p.refresh_from_db()
        self.assertFalse(p.aktiv)
        self.client.post(reverse('crm:produkt_delete', args=[p.pk]))
        self.assertFalse(CrmProdukt.objects.filter(pk=p.pk).exists())

    def test_aktiv_fuer_mandant(self):
        CrmProdukt.objects.create(mandant=self.m1, name='Inaktiv', aktiv=False)
        self.assertEqual(list(CrmProdukt.objects.aktiv_fuer_mandant(self.m1)), [self.p1])
