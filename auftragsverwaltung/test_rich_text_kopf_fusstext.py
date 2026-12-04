"""
Tests: Markdown/HTML-Quelltext in Kopf-/Fußtexten und Textbausteinen.

Wird HTML- oder Markdown-Quelltext in den Quill-Editor eingefügt, legt Quill
ihn als (escapten) Text ab. Er soll trotzdem gerendert angezeigt und gedruckt
werden. Reiner Text darf dabei nicht verändert werden.
"""

from datetime import date

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse

from auftragsverwaltung.models import DocumentType, SalesDocument, TextTemplate
from auftragsverwaltung.printing import SalesDocumentInvoiceContextBuilder
from auftragsverwaltung.utils import looks_like_markdown, render_rich_text
from core.models import Adresse, Mandant


class RenderRichTextTest(TestCase):
    """Unit-Tests für render_rich_text()."""

    def test_empty(self):
        self.assertEqual(render_rich_text(''), '')
        self.assertEqual(render_rich_text(None), '')
        self.assertEqual(render_rich_text('   '), '')

    def test_plain_quill_text_unchanged(self):
        content = '<p>Vielen Dank.</p><p><br></p><p>Mit freundlichen Grüßen</p>'
        self.assertEqual(render_rich_text(content), content)

    def test_plain_text_without_tags_unchanged(self):
        content = 'Mit freundlichen Grüßen\nIhr Team'
        self.assertEqual(render_rich_text(content), content)

    def test_plain_text_with_lt_sign_stays_text(self):
        content = '<p>Preis 5 &lt; 10</p>'
        self.assertEqual(render_rich_text(content), content)

    def test_formatted_quill_content_unchanged(self):
        content = '<p><strong>Fett</strong> und <em>kursiv</em></p><ol><li>Eins</li></ol>'
        self.assertEqual(render_rich_text(content), content)

    def test_pasted_html_source_is_rendered(self):
        content = (
            '<p>&lt;p&gt;Zahlbar &lt;b&gt;sofort&lt;/b&gt;&lt;/p&gt;</p>'
            '<p>&lt;ul&gt;&lt;li&gt;Punkt&lt;/li&gt;&lt;/ul&gt;</p>'
        )
        result = render_rich_text(content)
        self.assertIn('<strong>sofort</strong>', result)
        self.assertIn('<ul><li>Punkt</li></ul>', result)
        self.assertNotIn('&lt;', result)

    def test_pasted_html_source_is_sanitized(self):
        content = (
            '<p>&lt;script&gt;alert(1)&lt;/script&gt;'
            '&lt;p onclick="x()"&gt;Hallo&lt;/p&gt;'
            '&lt;a href="javascript:alert(1)"&gt;Link&lt;/a&gt;</p>'
        )
        result = render_rich_text(content)
        self.assertNotIn('script', result)
        self.assertNotIn('alert', result)
        self.assertNotIn('onclick', result)
        self.assertNotIn('javascript', result)
        self.assertIn('<p>Hallo</p>', result)

    def test_pasted_markdown_is_rendered(self):
        content = (
            '<p>## Bankverbindung</p>'
            '<p>**IBAN:** DE12 3456</p>'
            '<p>BIC: ABCDEF</p>'
            '<p><br></p>'
            '<p>- Punkt 1</p>'
            '<p>- Punkt 2</p>'
        )
        result = render_rich_text(content)
        self.assertIn('<h2>Bankverbindung</h2>', result)
        self.assertIn('<strong>IBAN:</strong>', result)
        # Einfache Zeilenumbrüche bleiben erhalten (nl2br)
        self.assertIn('<br>', result)
        self.assertIn('<li>Punkt 1</li>', result)
        self.assertNotIn('**', result)
        self.assertNotIn('##', result)

    def test_markdown_link(self):
        result = render_rich_text('<p>[Web](https://example.com)</p>')
        self.assertIn('<a href="https://example.com">Web</a>', result)

    def test_markdown_raw_html_is_sanitized(self):
        result = render_rich_text('<p>**fett** &lt;img src=x onerror=alert(1)&gt;</p>')
        self.assertIn('<strong>fett</strong>', result)
        self.assertNotIn('onerror', result)
        self.assertNotIn('<img', result)

    def test_idempotent(self):
        content = '<p>## Titel</p><p>**fett**</p>'
        once = render_rich_text(content)
        self.assertEqual(render_rich_text(once), once)

    def test_pasted_html_table_is_rendered_quill_compatible(self):
        content = (
            '<p>&lt;table border="1"&gt;&lt;thead&gt;&lt;tr&gt;&lt;th&gt;Bank&lt;/th&gt;'
            '&lt;th&gt;IBAN&lt;/th&gt;&lt;/tr&gt;&lt;/thead&gt;</p>'
            '<p>&lt;tbody&gt;&lt;tr&gt;&lt;td&gt;Sparkasse&lt;/td&gt;'
            '&lt;td colspan="2" onclick="x()"&gt;DE12&lt;/td&gt;&lt;/tr&gt;'
            '&lt;/tbody&gt;&lt;/table&gt;</p>'
        )
        result = render_rich_text(content)
        self.assertEqual(
            result,
            '<table><tbody>'
            '<tr><td data-row="row-1"><strong>Bank</strong></td>'
            '<td data-row="row-1"><strong>IBAN</strong></td></tr>'
            '<tr><td data-row="row-2">Sparkasse</td>'
            '<td data-row="row-2" colspan="2">DE12</td></tr>'
            '</tbody></table>',
        )
        self.assertEqual(render_rich_text(result), result)

    def test_markdown_table_without_blank_line(self):
        content = (
            '<p>Bankverbindung:</p>'
            '<p>| Bank | IBAN |</p>'
            '<p>|---|:---:|</p>'
            '<p>| Sparkasse | DE12 |</p>'
            '<p><br></p><p>Danke</p>'
        )
        result = render_rich_text(content)
        self.assertIn('<p>Bankverbindung:</p><table><tbody>', result)
        self.assertIn('<td data-row="row-1"><strong>Bank</strong></td>', result)
        self.assertIn('<td data-row="row-2">Sparkasse</td>', result)
        self.assertNotIn('|', result)
        self.assertEqual(render_rich_text(result), result)

    def test_quill_table_output_is_stable(self):
        """Vom Quill-Table-Modul zurückgeliefertes HTML bleibt erhalten."""
        content = (
            '<p>Vor</p><table><tbody><tr><td data-row="row-1">A</td>'
            '<td data-row="row-1">B</td></tr><tr><td data-row="row-2">C</td>'
            '<td data-row="row-2">D</td></tr></tbody></table><p>Nach</p>'
        )
        self.assertEqual(render_rich_text(content), content)

    def test_pathological_input_is_fast(self):
        """Keine quadratische Laufzeit bei vielen '<' (ReDoS-Schutz)."""
        import time
        for payload in ('<' * 40000, '<p' * 20000, '<script>' * 5000,
                        '<tr>' * 10000, '<p>' + '|---|\n' * 8000 + '</p>',
                        '<p>' + '&lt;script&gt;' * 3000 + '</p>'):
            start = time.monotonic()
            render_rich_text(payload)
            self.assertLess(time.monotonic() - start, 2.0)

    def test_looks_like_markdown(self):
        self.assertTrue(looks_like_markdown('# Titel'))
        self.assertTrue(looks_like_markdown('Das ist **wichtig**'))
        self.assertTrue(looks_like_markdown('- Punkt'))
        self.assertFalse(looks_like_markdown('Zahlbar innerhalb von 14 Tagen.'))
        self.assertFalse(looks_like_markdown('Betrag: 5 * 3 = 15'))


class RichTextIntegrationTest(TestCase):
    """Speichern über die Views und Ausgabe im Druck-Kontext."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser', password='testpass123', is_staff=True
        )
        self.company = Mandant.objects.create(
            name='Test GmbH', adresse='Teststraße 1', plz='12345', ort='Berlin',
            land='Deutschland', steuernummer='12/345/67890', ust_id_nr='DE123456789',
        )
        self.customer = Adresse.objects.create(
            firma='Kunde GmbH', name='Max Mustermann', strasse='Kundenstraße 10',
            plz='54321', ort='Hamburg', land='Deutschland', country_code='DE',
        )
        self.doc_type = DocumentType.objects.create(
            key='rechnung', name='Rechnung', prefix='R', is_invoice=True,
            requires_due_date=True,
        )
        self.client = Client()
        self.client.login(username='testuser', password='testpass123')

    def test_print_context_renders_stored_markdown(self):
        """Bereits gespeicherter Quelltext wird beim Druck gerendert."""
        document = SalesDocument.objects.create(
            company=self.company,
            document_type=self.doc_type,
            customer=self.customer,
            number='R26-00001',
            status='OPEN',
            issue_date=date.today(),
            header_text='<p>Vielen Dank für Ihren Auftrag.</p>',
            footer_text='<p>**Bankverbindung**</p><p>IBAN: DE12</p>',
        )
        context = SalesDocumentInvoiceContextBuilder().build_context(document)
        self.assertEqual(
            context['doc']['header_html'], '<p>Vielen Dank für Ihren Auftrag.</p>'
        )
        self.assertIn('<strong>Bankverbindung</strong>', context['doc']['footer_html'])
        self.assertNotIn('**', context['doc']['footer_html'])

    def test_texttemplate_create_renders_markdown(self):
        url = reverse('auftragsverwaltung:texttemplate_create')
        response = self.client.post(url, {
            'key': 'md_footer',
            'title': 'Markdown Fußtext',
            'type': 'FOOTER',
            'content': '<p>## Hinweis</p><p>- Zahlbar sofort</p>',
            'is_active': 'on',
            'sort_order': '0',
        })
        self.assertEqual(response.status_code, 302)
        template = TextTemplate.objects.get(key='md_footer')
        self.assertIn('<h2>Hinweis</h2>', template.content)
        self.assertIn('<li>Zahlbar sofort</li>', template.content)
