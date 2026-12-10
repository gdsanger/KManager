from datetime import date
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.test import TestCase

from core.models import Mandant
from crm.models import CrmBenutzerprofil, Lead
from crm.permissions import crm_benutzer_fuer_mandant, leads_sichtbar_fuer


def _mandant(name):
    return Mandant.objects.create(name=name, adresse='Weg 1', plz='12345', ort='Stadt')


def _user(name, gruppe, mandanten=(), **kw):
    user = User.objects.create_user(username=name, password='pw', **kw)
    user.groups.add(Group.objects.get(name=gruppe))
    CrmBenutzerprofil.objects.create(user=user).mandanten.set(mandanten)
    return user


class LeadModelTest(TestCase):
    def setUp(self):
        self.m = _mandant('M1')
        self.u = _user('u', 'CRM', [self.m])

    def _lead(self, **kw):
        daten = dict(mandant=self.m, titel='T', firma='F', verantwortlicher=self.u)
        daten.update(kw)
        return Lead.objects.create(**daten)

    def test_default_wahrscheinlichkeit(self):
        self.assertEqual(self._lead(status='ANGEBOT').wahrscheinlichkeit, 60)

    def test_explizite_wahrscheinlichkeit_bleibt(self):
        self.assertEqual(self._lead(wahrscheinlichkeit=33).wahrscheinlichkeit, 33)

    def test_gewonnen_und_wiedereroeffnen(self):
        lead = self._lead(wahrscheinlichkeit=30)
        lead.status = 'GEWONNEN'
        lead.save()
        self.assertEqual(lead.wahrscheinlichkeit, 100)
        self.assertEqual(lead.abgeschlossen_am, date.today())
        lead.status = 'NEU'
        lead.save()
        self.assertIsNone(lead.abgeschlossen_am)

    def test_verloren(self):
        lead = self._lead(status='VERLOREN', verlustgrund='Preis')
        self.assertEqual(lead.wahrscheinlichkeit, 0)
        self.assertIsNotNone(lead.abgeschlossen_am)

    def test_clean_firma_oder_nachname(self):
        with self.assertRaises(ValidationError):
            Lead(mandant=self.m, titel='T', verantwortlicher=self.u).full_clean()
        Lead(mandant=self.m, titel='T', nachname='Muster', verantwortlicher=self.u).full_clean()

    def test_clean_verlustgrund(self):
        lead = Lead(mandant=self.m, titel='T', firma='F', status='VERLOREN', verantwortlicher=self.u)
        with self.assertRaises(ValidationError) as ctx:
            lead.full_clean()
        self.assertIn('verlustgrund', ctx.exception.message_dict)

    def test_gewichtetes_volumen_und_str(self):
        lead = self._lead(volumen=Decimal('1000'), wahrscheinlichkeit=25)
        self.assertEqual(lead.gewichtetes_volumen, Decimal('250'))
        self.assertTrue(lead.ist_offen)
        self.assertEqual(str(lead), 'T (F)')

    def test_kontakt_name(self):
        self.assertEqual(self._lead(vorname='A', nachname='B').kontakt_name(), 'A B')
        self.assertEqual(self._lead().kontakt_name(), 'F')


class SichtbarkeitTest(TestCase):
    def setUp(self):
        self.m1, self.m2 = _mandant('M1'), _mandant('M2')
        self.a = _user('a', 'CRM', [self.m1])
        self.b = _user('b', 'CRM', [self.m1])
        self.leitung = _user('l', 'CRM-Leitung', [self.m1])
        self.admin = User.objects.create_superuser('root', 'r@x.de', 'pw')
        mk = lambda t, m, u: Lead.objects.create(mandant=m, titel=t, firma='F', verantwortlicher=u)
        self.la = mk('A', self.m1, self.a)
        self.lb = mk('B', self.m1, self.b)
        self.lfremd = mk('X', self.m2, self.a)

    def test_normal(self):
        self.assertEqual(list(leads_sichtbar_fuer(self.a)), [self.la])

    def test_leitung(self):
        self.assertEqual(set(leads_sichtbar_fuer(self.leitung)), {self.la, self.lb})

    def test_superuser(self):
        self.assertEqual(leads_sichtbar_fuer(self.admin).count(), 3)

    def test_benutzer_fuer_mandant(self):
        self.assertEqual(set(crm_benutzer_fuer_mandant(self.m1)), {self.a, self.b, self.leitung})
        self.assertEqual(set(crm_benutzer_fuer_mandant(self.m2)), set())
        self.a.is_active = False
        self.a.save()
        self.assertNotIn(self.a, crm_benutzer_fuer_mandant(self.m1))
