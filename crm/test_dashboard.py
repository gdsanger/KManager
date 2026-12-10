from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.models import Mandant
from crm.models import CrmBenutzerprofil, Lead
from crm.services.dashboard import faellige_wiedervorlagen, funnel_daten, kennzahlen
from vermietung.models import Aktivitaet


def _mandant(name):
    return Mandant.objects.create(name=name, adresse='Weg 1', plz='12345', ort='Stadt')


def _user(name, gruppe, mandanten=()):
    user = User.objects.create_user(username=name, password='pw', email=f'{name}@example.com')
    user.groups.add(Group.objects.get(name=gruppe))
    CrmBenutzerprofil.objects.create(user=user).mandanten.set(mandanten)
    return user


class DashboardBase(TestCase):
    def setUp(self):
        self.m1, self.m2 = _mandant('M1'), _mandant('M2')
        self.a = _user('a', 'CRM', [self.m1])
        self.b = _user('b', 'CRM', [self.m1])
        self.leitung = _user('leitung', 'CRM-Leitung', [self.m1])
        self.heute = timezone.localdate()

    def _lead(self, user=None, mandant=None, status='NEU', volumen='1000', wk=50, **kw):
        lead = Lead.objects.create(
            mandant=mandant or self.m1, titel='L', firma='F', status=status,
            volumen=Decimal(volumen), wahrscheinlichkeit=wk, verantwortlicher=user or self.a,
        )
        if kw:
            Lead.objects.filter(pk=lead.pk).update(**kw)
        return lead


class ServiceTest(DashboardBase):
    def test_funnel_reihenfolge_und_nullwerte(self):
        self._lead(status='ANGEBOT', volumen='100.10', wk=33)
        self._lead(status='ANGEBOT', volumen='200', wk=50)
        self._lead(status='GEWONNEN')
        daten = funnel_daten(Lead.objects.all())
        self.assertEqual([d['status'] for d in daten],
                         ['NEU', 'KONTAKTIERT', 'QUALIFIZIERT', 'ANGEBOT', 'VERHANDLUNG'])
        angebot = daten[3]
        self.assertEqual(angebot['anzahl'], 2)
        self.assertEqual(angebot['volumen'], Decimal('300.10'))
        self.assertEqual(angebot['gewichtet'], Decimal('133.0330'))
        self.assertEqual(daten[0], {'status': 'NEU', 'label': 'Neu', 'anzahl': 0,
                                    'volumen': Decimal('0'), 'gewichtet': Decimal('0')})

    def test_funnel_eine_abfrage(self):
        with self.assertNumQueries(1):
            funnel_daten(Lead.objects.all())

    def test_kennzahlen(self):
        jahr = self.heute.year
        self._lead(status='NEU', volumen='1000', wk=50,
                   erwartetes_abschlussdatum=self.heute)
        self._lead(status='VERHANDLUNG', volumen='500', wk=20)
        self._lead(status='GEWONNEN', volumen='700', abgeschlossen_am=date(jahr, 2, 1))
        self._lead(status='GEWONNEN', volumen='300', abgeschlossen_am=date(jahr, 3, 1))
        self._lead(status='GEWONNEN', volumen='999', abgeschlossen_am=date(jahr - 1, 3, 1))
        self._lead(status='VERLOREN', abgeschlossen_am=date(jahr, 4, 1))
        self._lead(status='VERLOREN', abgeschlossen_am=date(jahr, 5, 1))
        k = kennzahlen(Lead.objects.all(), jahr)
        self.assertEqual(k['offene_leads'], 2)
        self.assertEqual(k['pipeline_volumen'], Decimal('1500'))
        self.assertEqual(k['pipeline_gewichtet'], Decimal('600'))
        self.assertEqual(k['gewonnen_anzahl'], 2)
        self.assertEqual(k['gewonnen_volumen'], Decimal('1000'))
        self.assertEqual(k['verloren_anzahl'], 2)
        self.assertEqual(k['abschlussquote'], Decimal('50.0'))
        self.assertEqual(k['erwartet_monat_anzahl'], 1)
        self.assertEqual(k['erwartet_monat_volumen'], Decimal('1000'))

    def test_kennzahlen_ohne_abschluesse(self):
        k = kennzahlen(Lead.objects.none(), self.heute.year)
        self.assertIsNone(k['abschlussquote'])
        self.assertEqual(k['pipeline_volumen'], Decimal('0'))
        self.assertEqual(k['offene_leads'], 0)

    def test_wiedervorlagen(self):
        lead = self._lead()
        fremd = self._lead(user=self.b)

        def wv(lead, user, tage, status='OFFEN'):
            return Aktivitaet.objects.create(
                titel=f'wv{tage}', lead=lead, assigned_user=user, ersteller=user, status=status,
                faellig_am=self.heute + timedelta(days=tage),
            )
        spaet = wv(lead, self.a, 8)
        ueber = wv(lead, self.a, -3)
        bald = wv(lead, self.a, 7, 'IN_BEARBEITUNG')
        wv(lead, self.a, 1, 'ERLEDIGT')
        andere = wv(fremd, self.b, 2)
        leads = Lead.objects.all()
        self.assertEqual(list(faellige_wiedervorlagen(self.a, leads)), [ueber, bald])
        self.assertNotIn(spaet, faellige_wiedervorlagen(self.leitung, leads))
        self.assertIn(andere, faellige_wiedervorlagen(self.leitung, leads))


class ViewTest(DashboardBase):
    url = property(lambda self: reverse('crm:home'))

    def test_normaler_benutzer_sieht_nur_eigene(self):
        self._lead(user=self.a, volumen='100')
        self._lead(user=self.b, volumen='900')
        self._lead(mandant=self.m2, volumen='5000')
        self.client.force_login(self.a)
        k = self.client.get(self.url).context['kennzahlen']
        self.assertEqual(k['offene_leads'], 1)
        self.assertEqual(k['pipeline_volumen'], Decimal('100'))

    def test_leitung_sieht_mandant_aber_nicht_fremden(self):
        self._lead(user=self.a, volumen='100')
        self._lead(user=self.b, volumen='900')
        self._lead(mandant=self.m2, user=self.b, volumen='5000')
        self.client.force_login(self.leitung)
        k = self.client.get(self.url).context['kennzahlen']
        self.assertEqual(k['pipeline_volumen'], Decimal('1000'))
        k = self.client.get(self.url, {'verantwortlicher': self.a.pk}).context['kennzahlen']
        self.assertEqual(k['pipeline_volumen'], Decimal('100'))

    def test_manipulierte_filter_werden_ignoriert(self):
        self._lead(user=self.a, volumen='100')
        fremd = _user('fremd', 'CRM', [self.m2])
        self._lead(mandant=self.m2, user=fremd, volumen='5000')
        self.client.force_login(self.leitung)
        for params in ({'mandant': self.m2.pk}, {'verantwortlicher': fremd.pk}):
            k = self.client.get(self.url, params).context['kennzahlen']
            self.assertEqual(k['pipeline_volumen'], Decimal('100'), params)
        self.client.force_login(self.a)
        k = self.client.get(self.url, {'verantwortlicher': self.b.pk, 'mandant': self.m2.pk}).context['kennzahlen']
        self.assertEqual(k['offene_leads'], 1)

    def test_balken_links_enthalten_status_und_filter(self):
        self._lead()
        self.client.force_login(self.leitung)
        urls = self.client.get(self.url, {'verantwortlicher': self.a.pk}).context['funnel_chart']['urls']
        self.assertEqual(urls[0], f"{reverse('crm:lead_list')}?verantwortlicher={self.a.pk}&status=NEU")
        self.assertContains(self.client.get(self.url), 'crm-funnel-data')

    def test_tabelle_und_wiedervorlage(self):
        lead = self._lead(status='ANGEBOT')
        Aktivitaet.objects.create(
            titel='Nachfassen', lead=lead, assigned_user=self.a, ersteller=self.a,
            faellig_am=self.heute - timedelta(days=2),
        )
        self.client.force_login(self.a)
        r = self.client.get(self.url)
        self.assertContains(r, 'Gewichtetes Volumen')
        self.assertContains(r, 'Summe')
        self.assertContains(r, 'Nachfassen')
        self.assertContains(r, 'crm-wiedervorlage-ueberfaellig')

    def test_leerer_zustand(self):
        self.client.force_login(self.a)
        r = self.client.get(self.url)
        self.assertContains(r, 'Ersten Lead anlegen')
        self.assertNotContains(r, 'crm-funnel-data')

    def test_ohne_mandant_hinweis(self):
        ohne = _user('ohne', 'CRM', [])
        self.client.force_login(ohne)
        self.assertContains(self.client.get(self.url), 'noch kein Mandant zugewiesen')

    def test_queries_unabhaengig_von_leadanzahl(self):
        self.client.force_login(self.a)

        def zaehle():
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(self.url)
            return len(ctx)
        self._lead()
        wenig = zaehle()
        for _ in range(15):
            lead = self._lead(status='ANGEBOT')
            Aktivitaet.objects.create(titel='x', lead=lead, assigned_user=self.a, ersteller=self.a,
                                      faellig_am=self.heute)
        self.assertEqual(zaehle(), wenig)
