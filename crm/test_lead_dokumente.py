import shutil
import tempfile
from pathlib import Path

from django.contrib.auth.models import Group, User
from django.contrib.messages import get_messages
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Mandant
from crm.models import CrmBenutzerprofil, Lead
from vermietung.models import Dokument

PDF = b'%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n'


def _user(name, gruppe, mandanten=()):
    user = User.objects.create_user(username=name, password='pw')
    user.groups.add(Group.objects.get(name=gruppe))
    CrmBenutzerprofil.objects.create(user=user).mandanten.set(mandanten)
    return user


def _pdf(name, inhalt=PDF):
    return SimpleUploadedFile(name, inhalt, content_type='application/pdf')


class LeadDokumentTest(TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        override = override_settings(VERMIETUNG_DOCUMENTS_ROOT=self.root)
        override.enable()
        self.addCleanup(override.disable)

        self.m1 = Mandant.objects.create(name='M1', adresse='Weg 1', plz='12345', ort='Stadt')
        self.a = _user('a', 'CRM', [self.m1])
        self.b = _user('b', 'CRM', [self.m1])
        self.leitung = _user('leitung', 'CRM-Leitung', [self.m1])
        self.lead = Lead.objects.create(mandant=self.m1, titel='Lead A', firma='FA', verantwortlicher=self.a)
        self.upload_url = reverse('crm:lead_dokument_upload', args=[self.lead.pk])

    def _upload(self, dateien, user=None, **extra):
        self.client.force_login(user or self.a)
        return self.client.post(self.upload_url, {'dateien': dateien, **extra})

    def _dokument(self, name='x.pdf', uploaded_by=None):
        self.client.force_login(self.a)
        self._upload([_pdf(name)])
        return self.lead.dokumente.get(original_filename=name)

    def test_clean_ziel_lead(self):
        d = Dokument(original_filename='a.pdf', storage_path='lead/1/a.pdf', file_size=1, mime_type='application/pdf')
        with self.assertRaises(ValidationError):
            d.full_clean()
        d.lead = self.lead
        d.full_clean()
        self.assertEqual(d.get_entity_type(), 'lead')
        self.assertEqual(d.get_entity_id(), self.lead.pk)
        self.assertTrue(d.get_entity_display().startswith('Lead: '))
        d.adresse_id = 1
        with self.assertRaises(ValidationError):
            d.clean()

    def test_mehrfach_upload(self):
        r = self._upload([_pdf('a.pdf'), _pdf('b.pdf'), _pdf('c.pdf')], beschreibung='Angebote')
        self.assertRedirects(r, reverse('crm:lead_detail', args=[self.lead.pk]) + '#dokumente',
                             fetch_redirect_response=False)
        self.assertEqual(self.lead.dokumente.count(), 3)
        d = self.lead.dokumente.get(original_filename='a.pdf')
        self.assertEqual(d.uploaded_by, self.a)
        self.assertEqual(d.beschreibung, 'Angebote')
        self.assertTrue(d.get_absolute_path().exists())
        self.assertIn('3 Dokumente hochgeladen', [str(m) for m in get_messages(r.wsgi_request)])

    def test_htmx_liefert_partial(self):
        self.client.force_login(self.a)
        r = self.client.post(self.upload_url, {'dateien': [_pdf('a.pdf')]}, HTTP_HX_REQUEST='true')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'dokumente-bereich')
        self.assertContains(r, 'a.pdf')

    def test_ungueltige_datei_stoppt_rest_nicht(self):
        schlecht = SimpleUploadedFile('virus.exe', b'MZ\x90\x00binary', content_type='application/x-msdownload')
        r = self._upload([_pdf('gut.pdf'), schlecht])
        self.assertEqual(list(self.lead.dokumente.values_list('original_filename', flat=True)), ['gut.pdf'])
        texte = [str(m) for m in get_messages(r.wsgi_request)]
        self.assertTrue(any('virus.exe' in t for t in texte))
        self.assertIn('1 Dokument hochgeladen', texte)

    def test_zu_viele_dateien(self):
        r = self._upload([_pdf(f'{i}.pdf') for i in range(21)])
        self.assertEqual(self.lead.dokumente.count(), 0)
        self.assertTrue(any('höchstens 20' in str(m) for m in get_messages(r.wsgi_request)))

    def test_ohne_datei(self):
        self.client.force_login(self.a)
        self.client.post(self.upload_url, {})
        self.assertEqual(self.lead.dokumente.count(), 0)

    def test_gleicher_name_ueberschreibt_nicht(self):
        self._upload([_pdf('a.pdf', PDF + b'1')])
        self._upload([_pdf('a.pdf', PDF + b'22')])
        d1, d2 = self.lead.dokumente.order_by('pk')
        self.assertEqual(d1.original_filename, 'a.pdf')
        self.assertEqual(d2.original_filename, 'a.pdf')
        self.assertNotEqual(d1.storage_path, d2.storage_path)
        self.assertTrue(d2.storage_path.endswith('a_1.pdf'))
        self.assertEqual(d1.get_absolute_path().read_bytes(), PDF + b'1')
        self.assertEqual(d2.get_absolute_path().read_bytes(), PDF + b'22')
        for d in (d1, d2):
            r = self.client.get(reverse('crm:lead_dokument_download', args=[self.lead.pk, d.pk]))
            self.assertEqual(r.status_code, 200)

    def test_gleicher_name_im_selben_upload(self):
        self._upload([_pdf('a.pdf'), _pdf('a.pdf')])
        self.assertEqual(len({d.storage_path for d in self.lead.dokumente.all()}), 2)

    def test_download_und_vorschau(self):
        d = self._dokument()
        r = self.client.get(reverse('crm:lead_dokument_download', args=[self.lead.pk, d.pk]))
        self.assertIn('attachment', r['Content-Disposition'])
        self.assertEqual(b''.join(r.streaming_content), PDF)
        r = self.client.get(reverse('crm:lead_dokument_vorschau', args=[self.lead.pk, d.pk]))
        self.assertIn('inline', r['Content-Disposition'])

    def test_kein_zugriff_ohne_sicht_auf_lead(self):
        d = self._dokument()
        self.client.force_login(self.b)
        urls = [
            reverse('crm:lead_dokument_download', args=[self.lead.pk, d.pk]),
            reverse('crm:lead_dokument_vorschau', args=[self.lead.pk, d.pk]),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404, url)
        r = self.client.post(reverse('crm:lead_dokument_delete', args=[self.lead.pk, d.pk]))
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.post(self.upload_url, {'dateien': [_pdf('z.pdf')]}).status_code, 404)
        self.assertTrue(Dokument.objects.filter(pk=d.pk).exists())

    def test_vermietung_download_nur_mit_sicht_auf_lead(self):
        # Reine CRM-Benutzer werden von der Middleware vom Vermietungsbereich ferngehalten;
        # relevant sind Benutzer mit weiterer Berechtigung (hier: CRM-Benutzer b zusätzlich
        # ohne Reinheit über Staff/Superuser sowie ein Benutzer ohne CRM-Zugriff).
        d = self._dokument()
        url = reverse('vermietung:dokument_download', args=[d.pk])
        ohne_crm = User.objects.create_user(username='ohne', password='pw')
        self.client.force_login(ohne_crm)
        self.assertEqual(self.client.get(url).status_code, 404)
        admin = User.objects.create_superuser(username='root', password='pw', email='r@example.com')
        self.client.force_login(admin)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_loeschen_entfernt_datei(self):
        d = self._dokument()
        pfad = d.get_absolute_path()
        self.assertTrue(pfad.exists())
        r = self.client.post(reverse('crm:lead_dokument_delete', args=[self.lead.pk, d.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Dokument.objects.filter(pk=d.pk).exists())
        self.assertFalse(pfad.exists())

    def test_loeschen_berechtigung(self):
        fremd = Lead.objects.create(mandant=self.m1, titel='L', firma='F', verantwortlicher=self.b)

        def neu():
            return Dokument.objects.create(
                lead=fremd, original_filename='f.pdf', storage_path='lead/x/f.pdf',
                file_size=1, mime_type='application/pdf', uploaded_by=self.a)

        for user in (self.b, self.leitung):  # Verantwortlicher, Leitung
            d = neu()
            self.client.force_login(user)
            r = self.client.post(reverse('crm:lead_dokument_delete', args=[fremd.pk, d.pk]))
            self.assertEqual(r.status_code, 302)
            self.assertFalse(Dokument.objects.filter(pk=d.pk).exists())

    def test_loeschen_nicht_berechtigt(self):
        lead = Lead.objects.create(mandant=self.m1, titel='L', firma='F', verantwortlicher=self.a)
        c = _user('c', 'CRM', [self.m1])
        lead.verantwortlicher = c
        lead.save()
        d = Dokument.objects.create(lead=lead, original_filename='f.pdf', storage_path='lead/x/f.pdf',
                                    file_size=1, mime_type='application/pdf', uploaded_by=self.a)
        # a ist Uploader, aber CRM-Benutzer sehen nur eigene Leads -> 404 statt Löschen
        self.client.force_login(self.a)
        r = self.client.post(reverse('crm:lead_dokument_delete', args=[lead.pk, d.pk]))
        self.assertEqual(r.status_code, 404)
        self.assertTrue(Dokument.objects.filter(pk=d.pk).exists())

    def test_lead_loeschen_entfernt_dokumente_und_dateien(self):
        self._upload([_pdf('a.pdf'), _pdf('b.pdf')])
        pfade = [d.get_absolute_path() for d in self.lead.dokumente.all()]
        self.assertTrue(all(p.exists() for p in pfade))
        self.lead.delete()
        self.assertEqual(Dokument.objects.count(), 0)
        self.assertFalse(any(p.exists() for p in pfade))

    def test_tab_auf_detailseite(self):
        self._upload([_pdf('a.pdf')])
        r = self.client.get(reverse('crm:lead_detail', args=[self.lead.pk]))
        self.assertContains(r, 'id="tab-dokumente"')
        self.assertContains(r, 'a.pdf')
        self.assertContains(r, 'crm_dokument_upload.js')
