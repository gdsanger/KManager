"""
Tests für den Mandantenfilter in Aktivitäten-Kanban und -Listen.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import Mandant
from vermietung.models import Aktivitaet

User = get_user_model()


class AktivitaetMandantFilterTest(TestCase):
    """Mandantenfilter in Kanban, Liste, Serien-, Zugewiesen- und Erstellt-Liste."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='mf_user', password='testpass123', email='mf@example.com', is_staff=True
        )
        self.other = User.objects.create_user(
            username='mf_other', password='testpass123', email='mf2@example.com', is_staff=True
        )
        self.client.login(username='mf_user', password='testpass123')

        self.m1 = Mandant.objects.create(name='Alpha', adresse='A 1', plz='11111', ort='A')
        self.m2 = Mandant.objects.create(name='Beta', adresse='B 1', plz='22222', ort='B')

        def make(titel, mandant, **kw):
            return Aktivitaet.objects.create(
                titel=titel, status='OFFEN', prioritaet='NORMAL', mandant=mandant,
                ersteller=self.user, assigned_user=self.user, **kw
            )

        self.a1 = make('Akt Alpha', self.m1)
        self.a2 = make('Akt Beta', self.m2)
        self.a3 = make('Akt Ohne', None)
        # Serienflag direkt setzen (umgeht die Serien-Validierung des Modells)
        # Private Aktivität eines fremden Benutzers im Mandanten Alpha
        self.private = Aktivitaet.objects.create(
            titel='Akt Privat', status='OFFEN', prioritaet='NORMAL', mandant=self.m1,
            ersteller=self.other, assigned_user=self.other, privat=True
        )
        Aktivitaet.objects.update(ist_serie=True)

    def _titles_kanban(self, params):
        response = self.client.get(reverse('vermietung:aktivitaet_kanban'), params)
        self.assertEqual(response.status_code, 200)
        return {a.titel for a in response.context['aktivitaeten_offen']}, response

    def _titles_page(self, name, params):
        response = self.client.get(reverse(f'vermietung:{name}'), params)
        self.assertEqual(response.status_code, 200)
        return {a.titel for a in response.context['page_obj']}, response

    # Kanban
    def test_kanban_mandant(self):
        titles, response = self._titles_kanban({'filter': 'all', 'mandant': self.m1.id})
        self.assertEqual(titles, {'Akt Alpha'})
        self.assertEqual(response.context['mandant_filter'], str(self.m1.id))

    def test_kanban_ohne(self):
        titles, _ = self._titles_kanban({'filter': 'all', 'mandant': 'ohne'})
        self.assertEqual(titles, {'Akt Ohne'})

    def test_kanban_leer_und_ungueltig(self):
        for value in ('', 'abc', '1; DROP', '-1x'):
            titles, response = self._titles_kanban({'filter': 'all', 'mandant': value})
            self.assertEqual(titles, {'Akt Alpha', 'Akt Beta', 'Akt Ohne'}, value)
            self.assertEqual(response.context['mandant_filter'], '')

    def test_kanban_privacy_combined(self):
        titles, _ = self._titles_kanban({'filter': 'all', 'mandant': self.m1.id})
        self.assertNotIn('Akt Privat', titles)

    def test_kanban_dropdown_rendered(self):
        _, response = self._titles_kanban({'mandant': self.m2.id})
        self.assertContains(response, 'id="mandantFilterSelect"')
        self.assertContains(response, 'data-mandant-filter="%d"' % self.m2.id)
        self.assertContains(response, 'Ohne Mandant')

    # Listen
    def test_all_lists(self):
        for name in ('aktivitaet_list', 'aktivitaet_serie_list',
                     'aktivitaet_assigned_list', 'aktivitaet_created_list'):
            with self.subTest(view=name):
                titles, response = self._titles_page(name, {'mandant': self.m2.id})
                self.assertEqual(titles, {'Akt Beta'})
                self.assertContains(response, 'name="mandant"')
                titles, _ = self._titles_page(name, {'mandant': 'ohne'})
                self.assertEqual(titles, {'Akt Ohne'})
                titles, _ = self._titles_page(name, {'mandant': 'xyz'})
                self.assertEqual(titles, {'Akt Alpha', 'Akt Beta', 'Akt Ohne'})

    def test_list_privacy_and_search_combined(self):
        titles, _ = self._titles_page('aktivitaet_list', {'mandant': self.m1.id})
        self.assertEqual(titles, {'Akt Alpha'})
        titles, _ = self._titles_page('aktivitaet_list', {'mandant': self.m1.id, 'q': 'Beta'})
        self.assertEqual(titles, set())

    def test_pagination_keeps_mandant(self):
        for i in range(25):
            Aktivitaet.objects.create(
                titel=f'Bulk {i}', status='OFFEN', prioritaet='NORMAL', mandant=self.m2,
                ersteller=self.user, assigned_user=self.user
            )
        Aktivitaet.objects.update(ist_serie=True)
        for name in ('aktivitaet_list', 'aktivitaet_serie_list'):
            response = self.client.get(reverse(f'vermietung:{name}'), {'mandant': self.m2.id})
            self.assertContains(response, '&mandant=%d' % self.m2.id)
