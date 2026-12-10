from django.contrib.auth.models import AnonymousUser, Group, User
from django.test import TestCase
from django.urls import reverse

from core.models import Mandant
from crm.permissions import (
    crm_mandanten_fuer,
    ist_reiner_crm_benutzer,
    user_has_crm_access,
    user_is_crm_leitung,
)
from crm.models import CrmBenutzerprofil


def _mandant(name):
    return Mandant.objects.create(
        name=name, adresse='Weg 1', plz='12345', ort='Stadt',
    )


def _user(name, gruppen=(), **kwargs):
    user = User.objects.create_user(username=name, password='pw', **kwargs)
    for g in gruppen:
        user.groups.add(Group.objects.get(name=g))
    return user


class GruppenMigrationTest(TestCase):
    def test_gruppen_existieren(self):
        self.assertTrue(Group.objects.filter(name='CRM').exists())
        self.assertTrue(Group.objects.filter(name='CRM-Leitung').exists())


class PermissionHelperTest(TestCase):
    def test_access(self):
        self.assertFalse(user_has_crm_access(AnonymousUser()))
        self.assertFalse(user_has_crm_access(_user('x')))
        self.assertTrue(user_has_crm_access(_user('a', ['CRM'])))
        self.assertTrue(user_has_crm_access(_user('b', ['CRM-Leitung'])))
        self.assertTrue(user_has_crm_access(
            User.objects.create_superuser('s', 's@x.de', 'pw')))

    def test_leitung(self):
        self.assertFalse(user_is_crm_leitung(_user('a', ['CRM'])))
        self.assertTrue(user_is_crm_leitung(_user('b', ['CRM-Leitung'])))
        self.assertTrue(user_is_crm_leitung(
            User.objects.create_superuser('s', 's@x.de', 'pw')))

    def test_mandanten_fuer(self):
        m1, m2 = _mandant('M1'), _mandant('M2')
        su = User.objects.create_superuser('s', 's@x.de', 'pw')
        self.assertEqual(set(crm_mandanten_fuer(su)), {m1, m2})
        u = _user('u', ['CRM'])
        self.assertEqual(crm_mandanten_fuer(u).count(), 0)
        CrmBenutzerprofil.objects.create(user=u).mandanten.add(m1)
        u = User.objects.get(pk=u.pk)
        self.assertEqual(list(crm_mandanten_fuer(u)), [m1])

    def test_reiner_crm_benutzer(self):
        self.assertTrue(ist_reiner_crm_benutzer(_user('a', ['CRM'])))
        self.assertTrue(ist_reiner_crm_benutzer(_user('b', ['CRM', 'CRM-Leitung'])))
        self.assertFalse(ist_reiner_crm_benutzer(_user('c', ['CRM'], is_staff=True)))
        Group.objects.create(name='Vermietung')
        self.assertFalse(ist_reiner_crm_benutzer(_user('d', ['CRM', 'Vermietung'])))
        self.assertFalse(ist_reiner_crm_benutzer(_user('e')))
        self.assertFalse(ist_reiner_crm_benutzer(AnonymousUser()))


class MiddlewareTest(TestCase):
    PFADE = ['/', '/auftragsverwaltung/', '/finanzen/', '/vermietung/',
             '/lieferantenwesen/', '/admin/']

    def test_reiner_crm_wird_umgeleitet(self):
        self.client.force_login(_user('a', ['CRM']))
        for pfad in self.PFADE:
            r = self.client.get(pfad)
            self.assertRedirects(r, reverse('crm:home'), fetch_redirect_response=False,
                                 msg_prefix=pfad)

    def test_htmx_403(self):
        self.client.force_login(_user('a', ['CRM']))
        for pfad in self.PFADE:
            r = self.client.get(pfad, HTTP_HX_REQUEST='true')
            self.assertEqual(r.status_code, 403, pfad)

    def test_erlaubte_pfade(self):
        self.client.force_login(_user('a', ['CRM']))
        self.assertEqual(self.client.get('/crm/').status_code, 200)
        self.assertEqual(self.client.get('/profile/').status_code, 200)

    def test_andere_nicht_betroffen(self):
        Group.objects.create(name='Vermietung')
        andere = [
            _user('staff', ['CRM'], is_staff=True),
            _user('mix', ['CRM', 'Vermietung']),
            _user('normal'),
        ]
        for u in andere:
            self.client.force_login(u)
            r = self.client.get('/auftragsverwaltung/')
            self.assertFalse(r.status_code == 302 and r.url == reverse('crm:home'),
                             u.username)
            self.assertNotEqual(r.status_code, 403, u.username)


class HomeViewTest(TestCase):
    def test_ohne_zugriff_login_redirect(self):
        self.client.force_login(_user('x'))
        r = self.client.get('/crm/')
        self.assertEqual(r.status_code, 302)
        self.assertIn('/login/', r.url)

    def test_hinweis_ohne_mandant(self):
        self.client.force_login(_user('a', ['CRM']))
        r = self.client.get('/crm/')
        self.assertContains(r, 'Ihnen ist noch kein Mandant zugewiesen')
        self.assertContains(r, 'CRM-Dashboard')

    def test_mandanten_angezeigt(self):
        m = _mandant('Testmandant')
        u = _user('a', ['CRM'])
        CrmBenutzerprofil.objects.create(user=u).mandanten.add(m)
        self.client.force_login(u)
        r = self.client.get('/crm/')
        self.assertContains(r, 'Testmandant')
        self.assertNotContains(r, 'noch kein Mandant')

    def test_navigation(self):
        self.client.force_login(_user('a', ['CRM']))
        r = self.client.get('/crm/')
        self.assertContains(r, 'bi-people')
        self.assertNotContains(r, 'Auftragsverwaltung')
        self.assertNotContains(r, 'Support Portal')
        self.assertContains(r, 'Abmelden')
        self.client.force_login(_user('n'))
        r = self.client.get('/')
        self.assertNotContains(r, 'bi-people')
