from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Mandant
from crm.forms import WiedervorlageForm
from crm.models import CrmBenutzerprofil, Lead
from vermietung.models import Aktivitaet


def _mandant(name):
    return Mandant.objects.create(name=name, adresse='Weg 1', plz='12345', ort='Stadt')


def _user(name, gruppe, mandanten=()):
    user = User.objects.create_user(username=name, password='pw', email=f'{name}@example.com')
    user.groups.add(Group.objects.get(name=gruppe))
    CrmBenutzerprofil.objects.create(user=user).mandanten.set(mandanten)
    return user


class WiedervorlageTestBase(TestCase):
    def setUp(self):
        self.m1, self.m2 = _mandant('M1'), _mandant('M2')
        self.a = _user('a', 'CRM', [self.m1])
        self.b = _user('b', 'CRM', [self.m1])
        self.leitung = _user('leitung', 'CRM-Leitung', [self.m1])
        self.fremd = _user('fremd', 'CRM', [self.m2])
        self.lead_a = Lead.objects.create(mandant=self.m1, titel='Lead A', firma='FA', verantwortlicher=self.a)
        self.lead_b = Lead.objects.create(mandant=self.m1, titel='Lead B', firma='FB', verantwortlicher=self.b)
        self.heute = timezone.localdate()

    def _wv(self, lead=None, user=None, tage=1, **kw):
        daten = dict(
            titel='Nachfassen', lead=lead or self.lead_a, assigned_user=user or self.a,
            ersteller=self.a, faellig_am=self.heute + timedelta(days=tage),
        )
        daten.update(kw)
        return Aktivitaet.objects.create(**daten)

    def _post(self, **kw):
        daten = {'titel': 'Anrufen', 'faellig_am': (self.heute + timedelta(days=3)).isoformat(),
                 'prioritaet': 'NORMAL', 'beschreibung': ''}
        daten.update(kw)
        return daten


class WiedervorlageCrudTest(WiedervorlageTestBase):
    def test_anlegen_setzt_serverseitige_felder(self):
        self.client.force_login(self.a)
        r = self.client.post(reverse('crm:wiedervorlage_create', args=[self.lead_a.pk]), self._post())
        self.assertEqual(r.status_code, 200)
        wv = Aktivitaet.objects.get(titel='Anrufen')
        self.assertEqual(wv.lead, self.lead_a)
        self.assertEqual(wv.ersteller, self.a)
        self.assertEqual(wv.assigned_user, self.a)
        self.assertFalse(wv.privat)
        self.assertFalse(wv.ist_serie)
        self.assertIsNone(wv.mietobjekt)
        self.assertContains(r, 'Anrufen')

    def test_faelligkeit_ist_pflicht(self):
        self.client.force_login(self.a)
        r = self.client.post(reverse('crm:wiedervorlage_create', args=[self.lead_a.pk]), self._post(faellig_am=''))
        self.assertFalse(Aktivitaet.objects.exists())
        self.assertContains(r, 'text-danger')

    def test_beschreibung_wird_bereinigt(self):
        self.client.force_login(self.a)
        self.client.post(
            reverse('crm:wiedervorlage_create', args=[self.lead_a.pk]),
            self._post(beschreibung='Hallo <script>alert(1)</script><b>fett</b>'),
        )
        self.assertNotIn('<', Aktivitaet.objects.get().beschreibung)

    def test_normaler_benutzer_kann_nur_sich_selbst_zuweisen(self):
        self.client.force_login(self.a)
        self.client.post(
            reverse('crm:wiedervorlage_create', args=[self.lead_a.pk]),
            self._post(assigned_user=self.b.pk),
        )
        self.assertEqual(Aktivitaet.objects.get().assigned_user, self.a)
        form = WiedervorlageForm(lead=self.lead_a, user=self.a)
        self.assertNotIn('assigned_user', form.fields)

    def test_bearbeiten_aendert_zuweisung_fuer_normalen_benutzer_nicht(self):
        wv = self._wv()
        self.client.force_login(self.a)
        self.client.post(
            reverse('crm:wiedervorlage_edit', args=[self.lead_a.pk, wv.pk]),
            self._post(titel='Neu', assigned_user=self.b.pk),
        )
        wv.refresh_from_db()
        self.assertEqual(wv.titel, 'Neu')
        self.assertEqual(wv.assigned_user, self.a)

    def test_leitung_waehlt_crm_benutzer_des_mandanten(self):
        self.client.force_login(self.leitung)
        url = reverse('crm:wiedervorlage_create', args=[self.lead_a.pk])
        self.client.post(url, self._post(assigned_user=self.b.pk))
        self.assertEqual(Aktivitaet.objects.get().assigned_user, self.b)
        # Benutzer eines fremden Mandanten ist nicht wählbar.
        self.client.post(url, self._post(titel='X', assigned_user=self.fremd.pk))
        self.assertFalse(Aktivitaet.objects.filter(titel='X').exists())

    def test_leitung_standard_ist_verantwortlicher(self):
        form = WiedervorlageForm(lead=self.lead_a, user=self.leitung)
        self.assertEqual(form.fields['assigned_user'].initial, self.a.pk)

    def test_erledigt_und_loeschen(self):
        wv = self._wv()
        self.client.force_login(self.a)
        self.client.post(reverse('crm:wiedervorlage_erledigt', args=[self.lead_a.pk, wv.pk]))
        wv.refresh_from_db()
        self.assertEqual(wv.status, 'ERLEDIGT')
        self.client.post(reverse('crm:wiedervorlage_delete', args=[self.lead_a.pk, wv.pk]))
        self.assertFalse(Aktivitaet.objects.filter(pk=wv.pk).exists())

    def test_get_erledigt_nicht_erlaubt(self):
        wv = self._wv()
        self.client.force_login(self.a)
        r = self.client.get(reverse('crm:wiedervorlage_erledigt', args=[self.lead_a.pk, wv.pk]))
        self.assertEqual(r.status_code, 405)

    def test_detail_zeigt_tab_und_ueberfaellige(self):
        self._wv(titel='Alt', tage=-2)
        self._wv(titel='Fertig', tage=1, status='ERLEDIGT')
        self.client.force_login(self.a)
        r = self.client.get(reverse('crm:lead_detail', args=[self.lead_a.pk]))
        self.assertContains(r, 'tab-wiedervorlagen')
        self.assertContains(r, 'überfällig')
        self.assertContains(r, 'Fertig')


class WiedervorlageZugriffTest(WiedervorlageTestBase):
    def test_fremde_leads_liefern_404(self):
        wv = self._wv(lead=self.lead_b, user=self.b)
        self.client.force_login(self.a)
        args = [self.lead_b.pk, wv.pk]
        self.assertEqual(self.client.post(reverse('crm:wiedervorlage_create', args=[self.lead_b.pk]), self._post()).status_code, 404)
        self.assertEqual(self.client.get(reverse('crm:wiedervorlage_edit', args=args)).status_code, 404)
        self.assertEqual(self.client.post(reverse('crm:wiedervorlage_erledigt', args=args)).status_code, 404)
        self.assertEqual(self.client.post(reverse('crm:wiedervorlage_delete', args=args)).status_code, 404)
        wv.refresh_from_db()
        self.assertEqual(wv.status, 'OFFEN')

    def test_wiedervorlage_nur_ueber_eigenen_lead(self):
        wv = self._wv(lead=self.lead_b, user=self.b)
        self.client.force_login(self.a)
        r = self.client.post(reverse('crm:wiedervorlage_delete', args=[self.lead_a.pk, wv.pk]))
        self.assertEqual(r.status_code, 404)
        self.assertTrue(Aktivitaet.objects.filter(pk=wv.pk).exists())

    def test_anonym_wird_umgeleitet(self):
        r = self.client.get(reverse('crm:wiedervorlage_list'))
        self.assertEqual(r.status_code, 302)


class MeineWiedervorlagenTest(WiedervorlageTestBase):
    def test_gruppierung_und_eigene(self):
        self._wv(titel='W-Ueber', tage=-1)
        self._wv(titel='W-Heute', tage=0)
        self._wv(titel='W-Woche', tage=5)
        self._wv(titel='W-Spaeter', tage=30)
        self._wv(titel='W-Erledigt', tage=1, status='ERLEDIGT')
        self._wv(titel='W-Fremd', tage=1, lead=self.lead_b, user=self.b)
        self.client.force_login(self.a)
        r = self.client.get(reverse('crm:wiedervorlage_list'))
        gruppen = {g['titel']: [w.titel for w in g['eintraege']] for g in r.context['gruppen']}
        self.assertEqual(gruppen, {
            'Überfällig': ['W-Ueber'], 'Heute': ['W-Heute'],
            'Nächste 7 Tage': ['W-Woche'], 'Später': ['W-Spaeter'],
        })
        self.assertNotContains(r, 'W-Fremd')

    def test_leitung_filter_zustaendig(self):
        self._wv(titel='W-A', tage=1)
        self.client.force_login(self.leitung)
        self.assertNotContains(self.client.get(reverse('crm:wiedervorlage_list')), 'W-A')
        r = self.client.get(reverse('crm:wiedervorlage_list'), {'zustaendig': 'alle'})
        self.assertContains(r, 'W-A')

    def test_normaler_benutzer_kann_nicht_alle_sehen(self):
        self._wv(titel='W-B', tage=1, lead=self.lead_b, user=self.b)
        self.client.force_login(self.a)
        r = self.client.get(reverse('crm:wiedervorlage_list'), {'zustaendig': 'alle'})
        self.assertNotContains(r, 'W-B')

    def test_erledigt_aus_liste(self):
        wv = self._wv()
        self.client.force_login(self.a)
        r = self.client.post(reverse('crm:wiedervorlage_erledigt', args=[self.lead_a.pk, wv.pk]), {'von': 'liste'})
        self.assertEqual(r.content, b'')
        wv.refresh_from_db()
        self.assertEqual(wv.status, 'ERLEDIGT')


class LeadListeWiedervorlageTest(WiedervorlageTestBase):
    def test_naechste_wiedervorlage_ohne_n_plus_1(self):
        for i in range(5):
            lead = Lead.objects.create(mandant=self.m1, titel=f'L{i}', firma='F', verantwortlicher=self.a)
            self._wv(lead=lead, tage=i + 1)
        self.client.force_login(self.a)
        url = reverse('crm:lead_list')
        self.client.get(url)
        with self.assertNumQueries(self._queries(url)):
            self.client.get(url)
        r = self.client.get(url)
        self.assertContains(r, (self.heute + timedelta(days=1)).strftime('%d.%m.%Y'))

    def _queries(self, url):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as ctx:
            self.client.get(url)
        n = len(ctx)
        # Weitere Leads dürfen die Abfragezahl nicht erhöhen.
        for i in range(5):
            lead = Lead.objects.create(mandant=self.m1, titel=f'Z{i}', firma='F', verantwortlicher=self.a)
            self._wv(lead=lead, tage=i + 1)
        return n

    def test_warnicon_ohne_wiedervorlage(self):
        self.client.force_login(self.a)
        self.assertContains(self.client.get(reverse('crm:lead_list')), 'Keine Wiedervorlage')
        self._wv()
        self.assertNotContains(self.client.get(reverse('crm:lead_list')), 'Keine Wiedervorlage')

    def test_ueberfaellig_rot(self):
        self._wv(tage=-3)
        self.client.force_login(self.a)
        self.assertContains(self.client.get(reverse('crm:lead_list')), 'text-danger fw-bold')


class WiedervorlageVermietungTest(WiedervorlageTestBase):
    def test_context_display_und_url(self):
        wv = self._wv()
        self.assertEqual(wv.get_context_display(), f'Lead: {self.lead_a}')
        self.assertEqual(
            wv.get_bearbeiten_url(), reverse('crm:lead_detail', args=[self.lead_a.pk]) + '#wiedervorlagen',
        )
        normal = Aktivitaet.objects.create(titel='N', ersteller=self.a)
        self.assertEqual(normal.get_bearbeiten_url(), reverse('vermietung:aktivitaet_edit', args=[normal.pk]))

    def test_erinnerungsmail_verlinkt_auf_lead(self):
        wv = self._wv(tage=2)
        with patch('vermietung.management.commands.send_activity_reminders.send_mail') as mock_send:
            call_command('send_activity_reminders', stdout=StringIO())
        self.assertEqual(mock_send.call_count, 1)
        kontext = mock_send.call_args.kwargs.get('context') or mock_send.call_args[1]['context']
        self.assertTrue(kontext['activity_url'].endswith(
            reverse('crm:lead_detail', args=[self.lead_a.pk]) + '#wiedervorlagen'))
        wv.refresh_from_db()
        self.assertIsNotNone(wv.reminder_sent_at)

    def test_zuweisungsmail_verlinkt_auf_lead_und_sonst_auf_edit(self):
        with patch('vermietung.signals.send_mail') as mock_send:
            wv = Aktivitaet.objects.create(
                titel='W', lead=self.lead_a, assigned_user=self.b, ersteller=self.a,
                faellig_am=self.heute,
            )
            normal = Aktivitaet.objects.create(titel='N', assigned_user=self.b, ersteller=self.a)
        urls = [c.kwargs['context']['activity_url'] for c in mock_send.call_args_list]
        self.assertTrue(any(u.endswith(f'/crm/leads/{self.lead_a.pk}/#wiedervorlagen') for u in urls))
        self.assertTrue(any(u.endswith(reverse('vermietung:aktivitaet_edit', args=[normal.pk])) for u in urls))
        self.assertFalse(any(reverse('vermietung:aktivitaet_edit', args=[wv.pk]) in u for u in urls))

    def test_nicht_in_vermietung_ansichten(self):
        self._wv(titel='CRM-WV-Titel')
        su = User.objects.create_superuser('root', 'r@example.com', 'pw')
        self.client.force_login(su)
        for name in ['vermietung:aktivitaet_list', 'vermietung:aktivitaet_kanban',
                     'vermietung:aktivitaet_assigned_list', 'vermietung:aktivitaet_created_list',
                     'vermietung:aktivitaet_serie_list']:
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 200, name)
            self.assertNotContains(r, 'CRM-WV-Titel', msg_prefix=name)


class WiedervorlageMandantTest(WiedervorlageTestBase):
    def test_im_crm_angelegt_erhaelt_lead_mandant(self):
        self.client.force_login(self.a)
        self.client.post(reverse('crm:wiedervorlage_create', args=[self.lead_a.pk]), self._post())
        self.assertEqual(Aktivitaet.objects.get(titel='Anrufen').mandant, self.lead_a.mandant)

    def test_abweichender_mandant_wird_korrigiert(self):
        wv = self._wv(mandant=self.m2)
        self.assertEqual(wv.mandant_id, self.m1.pk)
        wv.mandant = self.m2
        wv.save()
        wv.refresh_from_db()
        self.assertEqual(wv.mandant_id, self.m1.pk)

    def test_ohne_lead_unveraendert(self):
        akt = Aktivitaet.objects.create(titel='N', ersteller=self.a, mandant=self.m2)
        self.assertEqual(akt.mandant_id, self.m2.pk)

    def test_mandantenwechsel_am_lead_zieht_wiedervorlagen_mit(self):
        wv1, wv2 = self._wv(), self._wv()
        self.lead_a.mandant = self.m2
        self.lead_a.save()
        for wv in (wv1, wv2):
            wv.refresh_from_db()
            self.assertEqual(wv.mandant_id, self.m2.pk)
