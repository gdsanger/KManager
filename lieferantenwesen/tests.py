"""
Tests for the Lieferantenwesen module.

Tests cover:
- InvoiceIn model and workflow
- InvoiceInLine auto-calculation
- View access control
- Approval workflow
- Supplier (Adresse with LIEFERANT type) matching
"""
import os
import re
import shutil
import tempfile
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import Adresse, Kostenart, Mandant
from lieferantenwesen.forms import InvoiceInForm
from lieferantenwesen.models import INVOICE_IN_STATUS, InvoiceIn, InvoiceInLine


class InvoiceInModelTest(TestCase):
    def setUp(self):
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Test Lieferant GmbH",
            strasse="Teststr. 1",
            plz="12345",
            ort="Teststadt",
            land="DE",
        )

    def _make_invoice(self, **kwargs):
        defaults = dict(
            invoice_no="RE-001",
            invoice_date=date(2026, 1, 15),
            supplier=self.supplier,
        )
        defaults.update(kwargs)
        return InvoiceIn.objects.create(**defaults)

    def test_default_status_is_draft(self):
        inv = self._make_invoice()
        self.assertEqual(inv.status, "DRAFT")

    def test_str_representation(self):
        inv = self._make_invoice()
        self.assertIn("RE-001", str(inv))
        self.assertIn("Test Lieferant GmbH", str(inv))

    def test_status_display_class(self):
        inv = self._make_invoice(status="APPROVED")
        self.assertEqual(inv.get_status_display_class(), "success")
        inv.status = "REJECTED"
        self.assertEqual(inv.get_status_display_class(), "danger")
        inv.status = "IN_REVIEW"
        self.assertEqual(inv.get_status_display_class(), "warning")

    def test_workflow_status_choices(self):
        status_values = [s[0] for s in INVOICE_IN_STATUS]
        self.assertIn("DRAFT", status_values)
        self.assertIn("EXTRACTED", status_values)
        self.assertIn("IN_REVIEW", status_values)
        self.assertIn("APPROVED", status_values)
        self.assertIn("REJECTED", status_values)

    def test_supplier_must_be_lieferant_type(self):
        """Test that only Adresse with LIEFERANT type can be assigned as supplier."""
        # Create a non-LIEFERANT Adresse
        kunde = Adresse.objects.create(
            adressen_type="KUNDE",
            name="Test Kunde GmbH",
            strasse="Kundenstr. 1",
            plz="54321",
            ort="Kundenstadt",
            land="DE",
        )
        # Try to create invoice with KUNDE type
        inv = InvoiceIn(
            invoice_no="RE-002",
            invoice_date=date(2026, 1, 20),
            supplier=kunde,
        )
        # Should raise ValidationError when clean() is called
        with self.assertRaises(ValidationError) as ctx:
            inv.clean()
        self.assertIn("supplier", ctx.exception.message_dict)


class InvoiceInLineTest(TestCase):
    def setUp(self):
        supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Auto Calc Lieferant",
            strasse="Str. 1",
            plz="11111",
            ort="Stadt",
            land="DE",
        )
        self.invoice = InvoiceIn.objects.create(
            invoice_no="RE-AUTO",
            invoice_date=date(2026, 2, 1),
            supplier=supplier,
        )

    def test_auto_calc_tax_and_gross(self):
        line = InvoiceInLine.objects.create(
            invoice=self.invoice,
            position_no=1,
            description="Test Position",
            net_amount=Decimal("100.00"),
            tax_rate=Decimal("19.00"),
        )
        self.assertEqual(line.tax_amount, Decimal("19.00"))
        self.assertEqual(line.gross_amount, Decimal("119.00"))

    def test_auto_calc_zero_vat(self):
        line = InvoiceInLine.objects.create(
            invoice=self.invoice,
            position_no=1,
            description="Steuerfreie Leistung",
            net_amount=Decimal("200.00"),
            tax_rate=Decimal("0.00"),
        )
        self.assertEqual(line.tax_amount, Decimal("0.00"))
        self.assertEqual(line.gross_amount, Decimal("200.00"))


class InvoiceViewAccessTest(TestCase):
    """Test that unauthenticated users are redirected and authenticated users can access views."""

    def setUp(self):
        self.client = Client()
        # Create a staff user for access
        self.user = User.objects.create_user(
            username="testuser", password="testpass", is_staff=True
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="View Test Lieferant",
            strasse="Viewstr. 1",
            plz="22222",
            ort="Viewstadt",
            land="DE",
        )

    def test_invoice_list_requires_login(self):
        url = reverse("lieferantenwesen:invoice_list")
        response = self.client.get(url)
        self.assertRedirects(response, f"/login/?next={url}", fetch_redirect_response=False)

    def test_invoice_list_accessible_for_staff(self):
        self.client.login(username="testuser", password="testpass")
        url = reverse("lieferantenwesen:invoice_list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_home_accessible_for_staff(self):
        self.client.login(username="testuser", password="testpass")
        url = reverse("lieferantenwesen:home")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_pdf_upload_page_accessible_for_staff(self):
        self.client.login(username="testuser", password="testpass")
        url = reverse("lieferantenwesen:invoice_upload_pdf")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)


class SidebarNavigationTest(TestCase):
    """Lieferantenwesen-Seiten erben das Auftragsverwaltungs-Layout (Sidebar)."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="sidebaruser", password="sidebarpass", is_staff=True
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Sidebar Lieferant",
            strasse="Sidebarstr. 1",
            plz="33333",
            ort="Sidebarstadt",
            land="DE",
        )
        self.invoice = InvoiceIn.objects.create(
            invoice_no="SB-001",
            invoice_date=date(2026, 4, 1),
            supplier=self.supplier,
            status="DRAFT",
        )
        self.client.login(username="sidebaruser", password="sidebarpass")

    def _urls(self):
        return [
            reverse("lieferantenwesen:home"),
            reverse("lieferantenwesen:invoice_list"),
            reverse("lieferantenwesen:invoice_detail", args=[self.invoice.pk]),
            reverse("lieferantenwesen:invoice_edit", args=[self.invoice.pk]),
            reverse("lieferantenwesen:invoice_create"),
            reverse("lieferantenwesen:invoice_upload_pdf"),
        ]

    def test_all_pages_render_the_auftragsverwaltung_sidebar(self):
        for url in self._urls():
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                content = response.content.decode()
                self.assertIn('id="sidebarMenu"', content)
                self.assertIn("AUFTRAGSVERWALTUNG MENÜ", content)
                # Mobile-Toggle inkl. Backdrop muss vorhanden sein
                self.assertIn('id="mobileMenuToggle"', content)
                self.assertIn('id="sidebarBackdrop"', content)

    def test_lieferantenwesen_sidebar_entry_is_active(self):
        response = self.client.get(reverse("lieferantenwesen:invoice_list"))
        content = response.content.decode()
        home_url = reverse("lieferantenwesen:home")
        match = re.search(
            r'<a class="nav-link([^"]*)" href="%s"' % re.escape(home_url), content
        )
        self.assertIsNotNone(match, "Sidebar-Eintrag Lieferantenwesen nicht gefunden")
        self.assertIn("active", match.group(1))

    def test_page_title_and_actions_are_rendered_exactly_once(self):
        response = self.client.get(reverse("lieferantenwesen:invoice_list"))
        content = response.content.decode()
        self.assertEqual(content.count("Eingangsrechnungen</h1>"), 1)
        upload_url = reverse("lieferantenwesen:invoice_upload_pdf")
        self.assertEqual(content.count('href="%s"' % upload_url), 1)

    def test_flash_messages_are_rendered_exactly_once(self):
        response = self.client.post(
            reverse("lieferantenwesen:invoice_delete", args=[self.invoice.pk]),
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertEqual(content.count('class="alert alert-success'), 1)

    def test_extra_css_and_extra_js_blocks_are_included(self):
        detail = self.client.get(
            reverse("lieferantenwesen:invoice_detail", args=[self.invoice.pk])
        )
        self.assertIn(".invoice-pdf-frame", detail.content.decode())

        upload = self.client.get(reverse("lieferantenwesen:invoice_upload_pdf"))
        self.assertIn("getElementById('pdf-upload-form')", upload.content.decode())


class ApprovalWorkflowTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Approval Lieferant",
            strasse="Approvalstr. 1",
            plz="33333",
            ort="Approvalstadt",
            land="DE",
        )
        self.invoice = InvoiceIn.objects.create(
            invoice_no="RE-WF-001",
            invoice_date=date(2026, 2, 15),
            supplier=self.supplier,
            status="IN_REVIEW",
        )

        # Create Geschäftsleitung group and user
        self.gl_group = Group.objects.create(name="Geschäftsleitung")
        self.gl_user = User.objects.create_user(
            username="gl_user", password="glpass", is_staff=True
        )
        self.gl_user.groups.add(self.gl_group)

        # Regular staff user (no GL group)
        self.regular_user = User.objects.create_user(
            username="regular", password="regpass", is_staff=True
        )

    def test_regular_user_cannot_approve(self):
        self.client.login(username="regular", password="regpass")
        url = reverse("lieferantenwesen:invoice_approve", kwargs={"pk": self.invoice.pk})
        response = self.client.post(url, {"action": "APPROVED", "approval_comment": ""})
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "IN_REVIEW")  # unchanged

    def test_gl_user_can_approve(self):
        self.client.login(username="gl_user", password="glpass")
        url = reverse("lieferantenwesen:invoice_approve", kwargs={"pk": self.invoice.pk})
        response = self.client.post(
            url, {"action": "APPROVED", "approval_comment": "Alles gut"}
        )
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "APPROVED")
        self.assertIsNotNone(self.invoice.approved_at)
        self.assertEqual(self.invoice.approved_by, self.gl_user)

    def test_gl_user_can_reject(self):
        self.client.login(username="gl_user", password="glpass")
        url = reverse("lieferantenwesen:invoice_approve", kwargs={"pk": self.invoice.pk})
        response = self.client.post(
            url, {"action": "REJECTED", "approval_comment": "Fehler im Beleg"}
        )
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "REJECTED")
        self.assertIsNotNone(self.invoice.rejected_at)
        self.assertEqual(self.invoice.rejected_by, self.gl_user)
        self.assertEqual(self.invoice.approval_comment, "Fehler im Beleg")

    def test_approved_invoice_cannot_be_edited(self):
        self.invoice.status = "APPROVED"
        self.invoice.save()
        self.client.login(username="gl_user", password="glpass")
        url = reverse("lieferantenwesen:invoice_edit", kwargs={"pk": self.invoice.pk})
        response = self.client.get(url)
        # Should redirect with an error message
        self.assertRedirects(
            response,
            reverse("lieferantenwesen:invoice_detail", kwargs={"pk": self.invoice.pk}),
            fetch_redirect_response=False,
        )


class ApprovalExpenseSnapshotTest(TestCase):
    """Bei der Freigabe wird das Aufwandskonto am Beleg festgeschrieben."""

    def setUp(self):
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT", name="Snap Lieferant", strasse="Str. 1",
            plz="33333", ort="Stadt", land="DE",
        )
        self.kostenart = Kostenart.objects.create(name="Büro", aufwandskonto="04930")
        self.other = Kostenart.objects.create(name="Reise", aufwandskonto="4670")
        gl_group = Group.objects.create(name="Geschäftsleitung")
        self.gl_user = User.objects.create_user(
            username="gl_snap", password="pw", is_staff=True
        )
        self.gl_user.groups.add(gl_group)
        self.client.login(username="gl_snap", password="pw")

    def _invoice(self, **kwargs):
        return InvoiceIn.objects.create(
            invoice_no="RE-SNAP", invoice_date=date(2026, 2, 15),
            supplier=self.supplier, status="IN_REVIEW",
            cost_type_main=self.kostenart, **kwargs,
        )

    def _approve(self, invoice, action="APPROVED"):
        url = reverse("lieferantenwesen:invoice_approve", kwargs={"pk": invoice.pk})
        return self.client.post(url, {"action": action, "approval_comment": ""})

    def test_header_snapshot_without_lines_keeps_leading_zero(self):
        invoice = self._invoice()
        self._approve(invoice)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "APPROVED")
        self.assertEqual(invoice.expense_account, "04930")

    def test_line_snapshot_prefers_line_cost_type_else_header(self):
        invoice = self._invoice()
        own = InvoiceInLine.objects.create(
            invoice=invoice, position_no=1, description="A",
            net_amount=Decimal("10.00"), tax_rate=Decimal("19.00"),
            cost_type_main_line=self.other,
        )
        inherited = InvoiceInLine.objects.create(
            invoice=invoice, position_no=2, description="B",
            net_amount=Decimal("10.00"), tax_rate=Decimal("19.00"),
        )
        self._approve(invoice)
        own.refresh_from_db()
        inherited.refresh_from_db()
        invoice.refresh_from_db()
        self.assertEqual(own.expense_account, "4670")
        self.assertEqual(inherited.expense_account, "04930")
        self.assertEqual(invoice.expense_account, "")

    def test_missing_account_does_not_block_approval(self):
        self.kostenart.aufwandskonto = ""
        self.kostenart.save()
        invoice = self._invoice()
        self._approve(invoice)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "APPROVED")
        self.assertEqual(invoice.expense_account, "")

    def test_rejection_does_not_snapshot(self):
        invoice = self._invoice()
        self._approve(invoice, "REJECTED")
        invoice.refresh_from_db()
        self.assertEqual(invoice.expense_account, "")

    def test_detail_page_shows_accounting_section(self):
        invoice = self._invoice()
        self._approve(invoice)
        response = self.client.get(
            reverse("lieferantenwesen:invoice_detail", kwargs={"pk": invoice.pk})
        )
        self.assertContains(response, "Buchhaltung")
        self.assertContains(response, "04930")

    def test_detail_page_flags_missing_account(self):
        invoice = self._invoice()
        response = self.client.get(
            reverse("lieferantenwesen:invoice_detail", kwargs={"pk": invoice.pk})
        )
        self.assertContains(response, "Kein Konto hinterlegt")


class ExpenseSnapshotBackfillTest(TestCase):
    """Datenmigration: Snapshot für freigegebene/bezahlte Rechnungen nachziehen."""

    def test_backfill_is_idempotent_and_keeps_existing_values(self):
        import importlib

        from django.apps import apps

        migration = importlib.import_module(
            "lieferantenwesen.migrations.0011_backfill_expense_account_snapshot"
        )
        supplier = Adresse.objects.create(
            adressen_type="LIEFERANT", name="BF", strasse="S 1",
            plz="11111", ort="O", land="DE",
        )
        ct = Kostenart.objects.create(name="Büro", aufwandskonto="04930")
        no_account = Kostenart.objects.create(name="Leer", aufwandskonto="")

        def make(no, status, cost_type=ct, **kw):
            return InvoiceIn.objects.create(
                invoice_no=no, invoice_date=date(2026, 1, 1), supplier=supplier,
                status=status, cost_type_main=cost_type, **kw,
            )

        approved = make("A", "APPROVED")
        paid = make("P", "PAID")
        draft = make("D", "DRAFT")
        empty = make("E", "APPROVED", cost_type=no_account)
        kept = make("K", "APPROVED", expense_account="1111")
        with_line = make("L", "APPROVED")
        line = InvoiceInLine.objects.create(
            invoice=with_line, position_no=1, description="x",
            net_amount=Decimal("10.00"), tax_rate=Decimal("19.00"),
        )

        migration.backfill(apps, None)
        migration.backfill(apps, None)

        for inv in (approved, paid, draft, empty, kept, with_line):
            inv.refresh_from_db()
        line.refresh_from_db()
        self.assertEqual(approved.expense_account, "04930")
        self.assertEqual(paid.expense_account, "04930")
        self.assertEqual(draft.expense_account, "")
        self.assertEqual(empty.expense_account, "")
        self.assertEqual(kept.expense_account, "1111")
        self.assertEqual(with_line.expense_account, "")
        self.assertEqual(line.expense_account, "04930")


class _InvoiceTableParser(HTMLParser):
    """Simple table parser to extract cell text from invoice list HTML."""

    def __init__(self):
        super().__init__()
        self.in_td = False
        self.current_data = []
        self.current_row = []
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.current_row = []
        if tag == "td":
            self.in_td = True
            self.current_data = []

    def handle_endtag(self, tag):
        if tag == "td":
            self.in_td = False
            cell_text = "".join(self.current_data).strip()
            self.current_row.append(cell_text)
        if tag == "tr" and self.current_row:
            self.rows.append(self.current_row)

    def handle_data(self, data):
        if self.in_td:
            self.current_data.append(data)


class InvoiceListStatusDisplayTest(TestCase):
    """Ensure list shows approval and payment flags derived from status."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="listuser", password="listpass", is_staff=True
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="List Lieferant",
            strasse="Listenstr. 1",
            plz="77777",
            ort="Liststadt",
            land="DE",
        )

    def _create_invoice(self, invoice_no, status):
        return InvoiceIn.objects.create(
            invoice_no=invoice_no,
            invoice_date=date(2026, 4, 1),
            supplier=self.supplier,
            status=status,
        )

    def _parse_rows(self, response):
        parser = _InvoiceTableParser()
        parser.feed(response.content.decode())
        return parser.rows

    def test_list_shows_approval_and_payment_indicators(self):
        self._create_invoice("APP-001", "APPROVED")
        self._create_invoice("PAID-001", "PAID")
        self._create_invoice("DR-001", "DRAFT")

        self.client.login(username="listuser", password="listpass")
        response = self.client.get(reverse("lieferantenwesen:invoice_list"))
        self.assertEqual(response.status_code, 200)

        rows = self._parse_rows(response)
        row_by_no = {row[0]: row for row in rows}

        # Column order: no, company, supplier, date, due, gross, approved?,
        # paid?, status, order, actions
        self.assertEqual(row_by_no["APP-001"][6], "Ja")
        self.assertEqual(row_by_no["APP-001"][7], "Nein")
        self.assertEqual(row_by_no["PAID-001"][6], "Nein")
        self.assertEqual(row_by_no["PAID-001"][7], "Ja")
        self.assertEqual(row_by_no["DR-001"][6], "Nein")
        self.assertEqual(row_by_no["DR-001"][7], "Nein")


class SupplierMatchServiceTest(TestCase):
    def setUp(self):
        Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Mustermann GmbH",
            strasse="Musterstr. 1",
            plz="80000",
            ort="München",
            land="DE",
        )

    def test_find_existing_supplier_by_name(self):
        from lieferantenwesen.services import SupplierMatchService

        service = SupplierMatchService()
        adresse, created = service.find_or_create("Mustermann GmbH")
        self.assertFalse(created)
        self.assertEqual(adresse.name, "Mustermann GmbH")
        self.assertEqual(adresse.adressen_type, "LIEFERANT")

    def test_create_new_supplier_when_no_match(self):
        from lieferantenwesen.services import SupplierMatchService

        service = SupplierMatchService()
        adresse, created = service.find_or_create(
            "Völlig Unbekannte AG", city="Berlin"
        )
        self.assertTrue(created)
        self.assertEqual(adresse.name, "Völlig Unbekannte AG")
        self.assertEqual(adresse.ort, "Berlin")
        self.assertEqual(adresse.adressen_type, "LIEFERANT")


class InvoiceExtractionServiceTest(TestCase):
    """Test the InvoiceExtractionService wrapper in lieferantenwesen."""

    def setUp(self):
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Test Extract Lieferant",
            strasse="Extractstr. 1",
            plz="44444",
            ort="Extractstadt",
            land="DE",
        )
        # Wie beim PDF-Upload: noch ungespeicherte Instanz ohne Kopfdaten,
        # damit die Belegerkennung Rechnungsnummer und -datum setzen kann.
        self.invoice = InvoiceIn(
            invoice_no="",
            supplier=self.supplier,
            status="DRAFT",
        )

    def test_extraction_service_calls_correct_method(self):
        """Test that InvoiceExtractionService calls extract_invoice_data (not extract_from_pdf)."""
        from unittest.mock import patch, MagicMock
        from lieferantenwesen.services import InvoiceExtractionService
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        # Mock the core extraction service
        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance

            # Mock successful extraction
            mock_dto = InvoiceDataDTO(
                belegnummer="RE-2026-001",
                belegdatum="2026-03-01",
                lieferant_name="Test Extract Lieferant",
                nettobetrag="100.00",
            )
            mock_instance.extract_invoice_data.return_value = mock_dto

            # Run extraction
            service = InvoiceExtractionService()
            result = service.extract_and_populate(self.invoice, "/tmp/test.pdf")

            # Verify extract_invoice_data was called (not extract_from_pdf)
            mock_instance.extract_invoice_data.assert_called_once_with("/tmp/test.pdf", user=None)

            # Verify invoice was updated
            self.assertEqual(result.status, "IN_REVIEW")
            self.assertEqual(result.invoice_no, "RE-2026-001")

    def test_extraction_maps_invoice_no_correctly(self):
        """Test that invoice number is mapped to invoice_no field."""
        from unittest.mock import patch, MagicMock
        from lieferantenwesen.services import InvoiceExtractionService
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance

            mock_dto = InvoiceDataDTO(
                belegnummer="INV-2026-999",
                belegdatum="2026-03-15",
                lieferant_name="Test Extract Lieferant",
            )
            mock_instance.extract_invoice_data.return_value = mock_dto

            service = InvoiceExtractionService()
            result = service.extract_and_populate(self.invoice, "/tmp/test.pdf")

            # Both fields should be populated
            self.assertEqual(result.invoice_no, "INV-2026-999")
            self.assertEqual(result.payment_reference, "INV-2026-999")

    def test_extraction_maps_payment_terms_and_due_date(self):
        """Test that payment terms and due date are extracted and mapped."""
        from unittest.mock import patch, MagicMock
        from lieferantenwesen.services import InvoiceExtractionService
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance

            mock_dto = InvoiceDataDTO(
                belegnummer="RE-TERMS-001",
                belegdatum="2026-03-01",
                faelligkeit="2026-04-01",
                zahlungsbedingungen="30 Tage netto",
                lieferant_name="Test Extract Lieferant",
            )
            mock_instance.extract_invoice_data.return_value = mock_dto

            service = InvoiceExtractionService()
            result = service.extract_and_populate(self.invoice, "/tmp/test.pdf")

            self.assertEqual(result.payment_terms_text, "30 Tage netto")
            self.assertEqual(result.due_date, date(2026, 4, 1))

    def test_extraction_service_reports_unavailable_service(self):
        """Fehlende KI-Konfiguration wird gemeldet, nicht stillschweigend geschluckt."""
        from unittest.mock import patch
        from lieferantenwesen.services import InvoiceExtractionService
        from core.services.base import ServiceNotConfigured

        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            MockExtractor.return_value.extract_invoice_data.side_effect = ServiceNotConfigured(
                "AI provider not configured"
            )

            service = InvoiceExtractionService()
            with self.assertRaises(ServiceNotConfigured):
                service.extract_and_populate(self.invoice, "/tmp/test.pdf")

    def test_extraction_service_reports_general_exception(self):
        """Auch unerwartete Fehler laufen nach oben – sonst fehlt die Ursache."""
        from unittest.mock import patch
        from lieferantenwesen.services import InvoiceExtractionService
        from core.services.ai.invoice_extraction import InvoiceExtractionError

        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            MockExtractor.return_value.extract_invoice_data.side_effect = (
                InvoiceExtractionError(
                    reason="Die KI-Auswertung ist fehlgeschlagen.",
                    detail="Request timed out",
                )
            )

            service = InvoiceExtractionService()
            with self.assertRaises(InvoiceExtractionError) as cm:
                service.extract_and_populate(self.invoice, "/tmp/test.pdf")

            self.assertEqual(cm.exception.detail, "Request timed out")

    def test_extraction_sets_invoice_date_from_belegdatum(self):
        """Das erkannte Belegdatum landet im Rechnungsdatum."""
        from unittest.mock import patch, MagicMock
        from lieferantenwesen.services import InvoiceExtractionService
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance
            mock_instance.extract_invoice_data.return_value = InvoiceDataDTO(
                belegnummer="RE-DATE-001",
                belegdatum="2026-07-12",
                faelligkeit="2026-08-11",
            )

            service = InvoiceExtractionService()
            result = service.extract_and_populate(self.invoice, "/tmp/test.pdf")

            self.assertEqual(result.invoice_date, date(2026, 7, 12))
            self.assertEqual(result.due_date, date(2026, 8, 11))

    def test_extraction_does_not_overwrite_existing_invoice_date(self):
        """Ein bereits gepflegtes Rechnungsdatum bleibt unangetastet."""
        from unittest.mock import patch, MagicMock
        from lieferantenwesen.services import InvoiceExtractionService
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        self.invoice.invoice_date = date(2026, 1, 5)
        self.invoice.invoice_no = "MANUELL-1"

        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance
            mock_instance.extract_invoice_data.return_value = InvoiceDataDTO(
                belegnummer="RE-KI-001",
                belegdatum="2026-07-12",
            )

            service = InvoiceExtractionService()
            result = service.extract_and_populate(self.invoice, "/tmp/test.pdf")

            self.assertEqual(result.invoice_date, date(2026, 1, 5))
            self.assertEqual(result.invoice_no, "MANUELL-1")

    def test_extraction_maps_service_period(self):
        """Der Leistungszeitraum aus dem Beleg wird übernommen."""
        from unittest.mock import patch, MagicMock
        from lieferantenwesen.services import InvoiceExtractionService
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance
            mock_instance.extract_invoice_data.return_value = InvoiceDataDTO(
                belegdatum="2026-07-12",
                leistungszeitraum_von="2026-06-01",
                leistungszeitraum_bis="2026-06-30",
            )

            service = InvoiceExtractionService()
            result = service.extract_and_populate(self.invoice, "/tmp/test.pdf")

            self.assertEqual(result.service_period_from, date(2026, 6, 1))
            self.assertEqual(result.service_period_to, date(2026, 6, 30))

    def test_extraction_ignores_unparsable_dates(self):
        """Unlesbare Datumsangaben werden verworfen, nicht durchgereicht."""
        from unittest.mock import patch, MagicMock
        from lieferantenwesen.services import InvoiceExtractionService
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance
            mock_instance.extract_invoice_data.return_value = InvoiceDataDTO(
                belegdatum="12.07.2026",
            )

            service = InvoiceExtractionService()
            result = service.extract_and_populate(self.invoice, "/tmp/test.pdf")

            self.assertIsNone(result.invoice_date)

    def test_populate_handles_missing_dto(self):
        """Liefert die KI nichts Auswertbares, bleibt der Beleg ein Entwurf."""
        from unittest.mock import patch, MagicMock
        from lieferantenwesen.services import InvoiceExtractionService

        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance
            mock_instance.extract_invoice_data.return_value = None

            service = InvoiceExtractionService()
            result = service.extract_and_populate(self.invoice, "/tmp/test.pdf")

            self.assertEqual(result.status, "DRAFT")
            self.assertIsNone(result.invoice_date)


class InvoiceCreateFromPdfTest(TestCase):
    """create_from_pdf(): Rechnungsdatum aus dem Beleg statt Erfassungsdatum."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="pdfuser", password="pdfpass", is_staff=True
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="PDF Lieferant",
            strasse="PDFstr. 1",
            plz="66666",
            ort="PDFstadt",
            land="DE",
        )

    def _pdf(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return SimpleUploadedFile(
            "rechnung.pdf", b"%PDF-1.4 fake", content_type="application/pdf"
        )

    def _create(self, dto):
        """create_from_pdf() mit gemockter KI ausführen – kein echter Anbieter."""
        from unittest.mock import patch, MagicMock
        from lieferantenwesen.services import InvoiceInService

        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance
            if isinstance(dto, Exception):
                mock_instance.extract_invoice_data.side_effect = dto
            else:
                mock_instance.extract_invoice_data.return_value = dto
            return InvoiceInService().create_from_pdf(self._pdf(), user=self.user)

    def _create_expecting_error(self, error):
        """create_from_pdf() mit fehlschlagender KI – die Exception zurückgeben."""
        with self.assertRaises(type(error)) as cm:
            self._create(error)
        return cm.exception

    def test_recognized_invoice_date_is_used(self):
        """Das im Beleg ausgewiesene Datum ersetzt das Erfassungsdatum."""
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        invoice = self._create(
            InvoiceDataDTO(
                belegnummer="RE-2026-4711",
                belegdatum="2026-07-12",
                faelligkeit="2026-08-11",
                lieferant_name="PDF Lieferant",
            )
        )

        invoice.refresh_from_db()
        self.assertEqual(invoice.invoice_date, date(2026, 7, 12))
        self.assertEqual(invoice.due_date, date(2026, 8, 11))
        self.assertEqual(invoice.invoice_no, "RE-2026-4711")
        self.assertNotEqual(invoice.invoice_date, timezone.localdate())

    def test_missing_invoice_date_falls_back_to_today_and_is_flagged(self):
        """Ohne erkanntes Belegdatum: heute – aber sichtbar markiert."""
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        invoice = self._create(InvoiceDataDTO(belegnummer="RE-OHNE-DATUM"))

        self.assertEqual(invoice.invoice_date, timezone.localdate())
        self.assertTrue(invoice.invoice_date_fallback)

    def test_unavailable_ai_creates_draft_with_flagged_fallback_date(self):
        """Ist die KI nicht verfügbar, bleibt der Entwurf erhalten – mit Fehler."""
        from core.services.base import ServiceNotConfigured

        exc = self._create_expecting_error(
            ServiceNotConfigured("AI provider not configured")
        )
        invoice = exc.invoice

        self.assertEqual(invoice.status, "DRAFT")
        self.assertEqual(invoice.invoice_date, timezone.localdate())
        self.assertTrue(invoice.invoice_date_fallback)
        self.assertIsNotNone(invoice.pk)
        self.assertTrue(invoice.pdf_file)

    def test_failed_extraction_keeps_uploaded_pdf_as_draft(self):
        """Scheitert die Erkennung, bleibt der Beleg als Entwurf erhalten."""
        from core.services.ai.invoice_extraction import InvoiceExtractionError

        exc = self._create_expecting_error(
            InvoiceExtractionError(
                reason="Die KI hat keine auswertbaren Daten zurückgeliefert.",
                detail="Kein JSON",
            )
        )
        invoice = exc.invoice

        self.assertIsNotNone(invoice.pk)
        self.assertEqual(invoice.status, "DRAFT")
        self.assertTrue(invoice.pdf_file)
        self.assertEqual(invoice.invoice_date, timezone.localdate())
        self.assertTrue(invoice.invoice_date_fallback)

    def test_recognized_date_is_not_flagged_as_fallback(self):
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        invoice = self._create(InvoiceDataDTO(belegdatum="2026-07-12"))

        self.assertFalse(invoice.invoice_date_fallback)

    def test_service_period_is_stored(self):
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        invoice = self._create(
            InvoiceDataDTO(
                belegdatum="2026-07-12",
                leistungszeitraum_von="2026-06-01",
                leistungszeitraum_bis="2026-06-30",
            )
        )

        invoice.refresh_from_db()
        self.assertEqual(invoice.service_period_from, date(2026, 6, 1))
        self.assertEqual(invoice.service_period_to, date(2026, 6, 30))

    def test_upload_view_warns_about_fallback_date(self):
        """Der Anwender wird nach dem Upload auf das Ersatzdatum hingewiesen."""
        from unittest.mock import patch, MagicMock
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        self.client.force_login(self.user)
        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance
            mock_instance.extract_invoice_data.return_value = InvoiceDataDTO(
                belegnummer="RE-OHNE-DATUM"
            )
            response = self.client.post(
                reverse("lieferantenwesen:invoice_upload_pdf"),
                {"pdf_file": self._pdf()},
                follow=True,
            )

        texts = [str(m) for m in response.context["messages"]]
        self.assertTrue(
            any("Rechnungsdatum konnte nicht" in t for t in texts),
            f"Kein Hinweis auf das Ersatzdatum in {texts}",
        )

    def test_upload_view_does_not_warn_when_date_recognized(self):
        from unittest.mock import patch, MagicMock
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        self.client.force_login(self.user)
        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance
            mock_instance.extract_invoice_data.return_value = InvoiceDataDTO(
                belegnummer="RE-MIT-DATUM", belegdatum="2026-07-12"
            )
            response = self.client.post(
                reverse("lieferantenwesen:invoice_upload_pdf"),
                {"pdf_file": self._pdf()},
                follow=True,
            )

        texts = [str(m) for m in response.context["messages"]]
        self.assertFalse(any("Rechnungsdatum konnte nicht" in t for t in texts))

    def test_invoice_appears_in_datev_period_of_recognized_date(self):
        """Der Beleg fällt in den Buchungsstapel seines Rechnungsdatums."""
        from core.services.ai.invoice_extraction import InvoiceDataDTO
        from finanzen.models import CompanyAccountingSettings
        from finanzen.services import datev_export

        company = Mandant.objects.create(
            name="DATEV Mandant", adresse="Str. 1", plz="12345", ort="Stadt"
        )
        CompanyAccountingSettings.objects.create(
            company=company,
            datev_consultant_number="1001",
            datev_client_number="1",
            revenue_account_0="8000",
            revenue_account_7="8300",
            revenue_account_19="8400",
        )
        kostenart = Kostenart.objects.create(name="Bürobedarf", aufwandskonto="4930")

        invoice = self._create(
            InvoiceDataDTO(
                belegnummer="RE-DATEV-1",
                belegdatum="2026-07-12",
                nettobetrag="100.00",
                umsatzsteuer="19.00",
                bruttobetrag="119.00",
            )
        )
        invoice.company = company
        invoice.cost_type_main = kostenart
        invoice.status = "APPROVED"
        invoice.save()

        july = datev_export.build_preview(company, date(2026, 7, 1), date(2026, 7, 31))
        self.assertIn(invoice.pk, [i.pk for i in july.incoming_invoices])

        august = datev_export.build_preview(company, date(2026, 8, 1), date(2026, 8, 31))
        self.assertNotIn(invoice.pk, [i.pk for i in august.incoming_invoices])


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class InvoiceUploadExtractionFailureTest(TestCase):
    """
    Scheitert die KI-Analyse, muss die Oberfläche die **Ursache** nennen.

    Der KI-Aufruf wird auf Anbieter-Ebene ersetzt, damit Router, Job-Historie
    und Belegerkennung real durchlaufen – nur der Netzaufruf entfällt.
    """

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        from core.models import AIModel, AIProvider

        self.user = User.objects.create_user(
            username="aiuser", password="aipass", is_staff=True
        )
        self.provider = AIProvider.objects.create(
            name="Test OpenAI", provider_type="OpenAI", api_key="sk-test"
        )
        self.model = AIModel.objects.create(
            provider=self.provider, name="Test Model", model_id="gpt-test"
        )
        self.url = reverse("lieferantenwesen:invoice_upload_pdf")
        self.client.force_login(self.user)

    def _pdf(self):
        return SimpleUploadedFile(
            "rechnung.pdf", b"%PDF-1.4 fake", content_type="application/pdf"
        )

    def _upload(self, provider_behaviour):
        """
        PDF hochladen; *provider_behaviour* ersetzt den Anbieteraufruf.

        Ist es eine Exception, wird sie geworfen, sonst als Antworttext des
        Modells zurückgegeben.
        """
        from unittest.mock import MagicMock, patch

        from core.services.ai.schemas import AIResponse

        provider = MagicMock()
        if isinstance(provider_behaviour, Exception):
            provider.process_pdf_with_responses_api.side_effect = provider_behaviour
        else:
            provider.process_pdf_with_responses_api.return_value = AIResponse(
                text=provider_behaviour,
                raw={},
                input_tokens=10,
                output_tokens=20,
                model=self.model.model_id,
                provider=self.provider.provider_type,
            )

        with patch(
            "core.services.ai.router.AIRouter._get_provider_instance",
            return_value=provider,
        ):
            return self.client.post(
                self.url, {"pdf_file": self._pdf()}, follow=True
            )

    @staticmethod
    def _messages(response):
        return [str(m) for m in response.context["messages"]]

    def test_unparsable_answer_names_the_cause(self):
        """Kein gültiges JSON: Die Meldung sagt genau das."""
        response = self._upload("Ich kann diese Rechnung leider nicht lesen.")

        texts = self._messages(response)
        self.assertTrue(
            any("keine auswertbaren Daten" in t for t in texts),
            f"Ursache fehlt in {texts}",
        )
        self.assertFalse(any("hochgeladen und analysiert" in t for t in texts))
        # Der Anfang der Modellantwort steht als technisches Detail dabei.
        self.assertTrue(any("Ich kann diese Rechnung" in t for t in texts))

    def test_failed_upload_lands_on_the_created_draft(self):
        """Der Beleg ist angelegt, der Anwender landet im Bearbeitungsformular."""
        response = self._upload("kein json")

        invoice = InvoiceIn.objects.latest("pk")
        self.assertEqual(invoice.status, "DRAFT")
        self.assertTrue(invoice.pdf_file)
        self.assertEqual(
            response.redirect_chain[-1][0],
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk}),
        )

    def test_provider_error_is_shown_and_logged_as_job(self):
        """Anbieterfehler: Meldung nennt ihn, der KI-Job steht auf Error."""
        from core.models import AIJobsHistory

        response = self._upload(RuntimeError("Request timed out after 60s"))

        texts = self._messages(response)
        self.assertTrue(
            any("Request timed out after 60s" in t for t in texts),
            f"Anbieterfehler fehlt in {texts}",
        )
        self.assertFalse(any("hochgeladen und analysiert" in t for t in texts))

        job = AIJobsHistory.objects.latest("pk")
        self.assertEqual(job.status, "Error")
        self.assertIn("Request timed out after 60s", job.error_message)
        # Staff bekommt den Job aus der Meldung heraus verlinkt.
        self.assertTrue(
            any(
                reverse("admin:core_aijobshistory_change", args=[job.pk]) in t
                for t in texts
            ),
            f"Kein Link auf den KI-Job in {texts}",
        )

    def test_job_link_only_for_staff(self):
        """Ohne Staff-Rechte kein Link auf die Administration."""
        from core.models import AIJobsHistory

        group = Group.objects.create(name="Lieferantenwesen")
        member = User.objects.create_user(username="member", password="memberpass")
        member.groups.add(group)
        self.client.force_login(member)

        response = self._upload(RuntimeError("Request timed out after 60s"))

        texts = self._messages(response)
        job = AIJobsHistory.objects.latest("pk")
        self.assertFalse(
            any(
                reverse("admin:core_aijobshistory_change", args=[job.pk]) in t
                for t in texts
            )
        )
        # Ursache und technische Meldung bleiben trotzdem sichtbar.
        self.assertTrue(any("Request timed out after 60s" in t for t in texts))

    def test_missing_ai_configuration_points_to_administration(self):
        """Ohne aktives Modell: eigene Meldung statt technischem Fehler."""
        from core.models import AIModel

        AIModel.objects.update(is_active=False)

        response = self._upload("{}")

        texts = self._messages(response)
        self.assertTrue(
            any("kein aktives KI-Modell konfiguriert" in t for t in texts),
            f"Hinweis auf die KI-Konfiguration fehlt in {texts}",
        )
        self.assertTrue(any("Administration" in t for t in texts))
        self.assertFalse(any("hochgeladen und analysiert" in t for t in texts))

        invoice = InvoiceIn.objects.latest("pk")
        self.assertEqual(invoice.status, "DRAFT")
        self.assertEqual(
            response.redirect_chain[-1][0],
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk}),
        )

    def test_successful_extraction_still_reports_success(self):
        """Der erfolgreiche Durchlauf verhält sich unverändert."""
        import json

        answer = json.dumps(
            {
                "lieferant_name": "KI Lieferant GmbH",
                "belegnummer": "RE-2026-77",
                "belegdatum": "2026-07-12",
                "nettobetrag": "100.00",
            }
        )
        response = self._upload(answer)

        texts = self._messages(response)
        self.assertTrue(any("hochgeladen und analysiert" in t for t in texts))
        self.assertFalse(any("fehlgeschlagen" in t for t in texts))

        invoice = InvoiceIn.objects.latest("pk")
        self.assertEqual(invoice.status, "IN_REVIEW")
        self.assertEqual(invoice.invoice_no, "RE-2026-77")
        self.assertEqual(invoice.invoice_date, date(2026, 7, 12))
        self.assertEqual(invoice.supplier.name, "KI Lieferant GmbH")
        self.assertEqual(
            response.redirect_chain[-1][0],
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk}),
        )


class InvoiceDeleteTest(TestCase):
    """Test delete functionality for InvoiceIn."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="deleteuser", password="deletepass", is_staff=True
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Delete Test Lieferant",
            strasse="Deletestr. 1",
            plz="55555",
            ort="Deletestadt",
            land="DE",
        )

    def test_delete_invoice_without_pdf(self):
        """Test deleting an invoice without a PDF file."""
        invoice = InvoiceIn.objects.create(
            invoice_no="DEL-001",
            invoice_date=date(2026, 3, 1),
            supplier=self.supplier,
        )

        self.client.login(username="deleteuser", password="deletepass")
        url = reverse("lieferantenwesen:invoice_delete", kwargs={"pk": invoice.pk})
        response = self.client.post(url)

        # Should redirect to list
        self.assertRedirects(response, reverse("lieferantenwesen:invoice_list"), fetch_redirect_response=False)

        # Invoice should be deleted
        self.assertFalse(InvoiceIn.objects.filter(pk=invoice.pk).exists())

    def test_delete_invoice_with_lines(self):
        """Test that deleting an invoice also deletes its line items (cascade)."""
        invoice = InvoiceIn.objects.create(
            invoice_no="DEL-002",
            invoice_date=date(2026, 3, 1),
            supplier=self.supplier,
        )
        line = InvoiceInLine.objects.create(
            invoice=invoice,
            position_no=1,
            description="Test Line",
            net_amount=Decimal("100.00"),
        )

        self.client.login(username="deleteuser", password="deletepass")
        url = reverse("lieferantenwesen:invoice_delete", kwargs={"pk": invoice.pk})
        response = self.client.post(url)

        # Both invoice and line should be deleted
        self.assertFalse(InvoiceIn.objects.filter(pk=invoice.pk).exists())
        self.assertFalse(InvoiceInLine.objects.filter(pk=line.pk).exists())

    def test_delete_requires_post(self):
        """Test that delete endpoint requires POST method."""
        invoice = InvoiceIn.objects.create(
            invoice_no="DEL-003",
            invoice_date=date(2026, 3, 1),
            supplier=self.supplier,
        )

        self.client.login(username="deleteuser", password="deletepass")
        url = reverse("lieferantenwesen:invoice_delete", kwargs={"pk": invoice.pk})
        response = self.client.get(url)

        # Should return method not allowed
        self.assertEqual(response.status_code, 405)

        # Invoice should still exist
        self.assertTrue(InvoiceIn.objects.filter(pk=invoice.pk).exists())


class LineItemsExtractionTest(TestCase):
    """Test extraction of line items from invoices."""

    def setUp(self):
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Line Test Lieferant",
            strasse="Linestr. 1",
            plz="66666",
            ort="Linestadt",
            land="DE",
        )

    def test_create_lines_from_dto(self):
        """Test that line items are created from DTO."""
        from unittest.mock import MagicMock
        from lieferantenwesen.services import InvoiceInService
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        invoice = InvoiceIn.objects.create(
            invoice_no="LINE-001",
            invoice_date=date(2026, 3, 1),
            supplier=self.supplier,
        )

        dto = InvoiceDataDTO(
            belegnummer="LINE-001",
            positionen=[
                {
                    "position_no": 1,
                    "description": "Test Item 1",
                    "quantity": "2.0",
                    "unit": "Stk",
                    "unit_price": "50.00",
                    "net_amount": "100.00",
                    "tax_rate": "19.00",
                    "tax_amount": "19.00",
                    "gross_amount": "119.00",
                },
                {
                    "position_no": 2,
                    "description": "Test Item 2",
                    "net_amount": "200.00",
                    "tax_rate": "19.00",
                },
            ],
        )

        service = InvoiceInService()
        service._create_lines_from_dto(invoice, dto)

        # Check that lines were created
        lines = invoice.lines.all()
        self.assertEqual(lines.count(), 2)

        line1 = lines.get(position_no=1)
        self.assertEqual(line1.description, "Test Item 1")
        self.assertEqual(line1.quantity, Decimal("2.0"))
        self.assertEqual(line1.unit, "Stk")
        self.assertEqual(line1.net_amount, Decimal("100.00"))

        line2 = lines.get(position_no=2)
        self.assertEqual(line2.description, "Test Item 2")
        self.assertEqual(line2.net_amount, Decimal("200.00"))


class LineNetAmountDerivationTest(TestCase):
    """
    Positionen ohne ``net_amount`` dürfen den Import nicht sprengen.

    ``InvoiceInLine.net_amount`` ist Pflichtfeld; die Belegerkennung liefert
    den Nettobetrag aber nicht immer. Er wird deshalb aus den vorhandenen
    Werten hergeleitet – und wenn das nicht geht, wird die Position
    übersprungen statt geraten.
    """

    def setUp(self):
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Ableitung Lieferant",
            strasse="Ableitungsstr. 1",
            plz="66666",
            ort="Ableitungsstadt",
            land="DE",
        )

    def _invoice(self, **kwargs):
        return InvoiceIn.objects.create(
            invoice_no=kwargs.pop("invoice_no", "DERIVE-001"),
            invoice_date=date(2026, 3, 1),
            supplier=self.supplier,
            **kwargs,
        )

    def _create_lines(self, invoice, positionen):
        from core.services.ai.invoice_extraction import InvoiceDataDTO
        from lieferantenwesen.services import InvoiceInService

        dto = InvoiceDataDTO(belegnummer=invoice.invoice_no, positionen=positionen)
        return InvoiceInService()._create_lines_from_dto(invoice, dto)

    def test_net_amount_derived_from_gross_and_tax_rate(self):
        """Der Fall aus dem Fehlerbild: nur Brutto und Steuersatz."""
        invoice = self._invoice()

        created, skipped = self._create_lines(
            invoice,
            [
                {
                    "position_no": 1,
                    "description": "IDO-3000 USB-C MULTIP DOCKING STATI",
                    "quantity": "1.000",
                    "unit_price": "119.9900",
                    "tax_rate": "19.00",
                    "gross_amount": "119.99",
                }
            ],
        )

        self.assertEqual((created, skipped), (1, 0))
        line = invoice.lines.get()
        self.assertEqual(line.net_amount, Decimal("100.83"))
        self.assertEqual(line.tax_amount, Decimal("19.16"))
        self.assertEqual(line.gross_amount, Decimal("119.99"))
        # Netto + Steuer müssen exakt den Bruttobetrag ergeben.
        self.assertEqual(line.net_amount + line.tax_amount, line.gross_amount)

    def test_net_amount_derived_from_gross_and_tax_amount(self):
        invoice = self._invoice()

        created, skipped = self._create_lines(
            invoice,
            [
                {
                    "position_no": 1,
                    "description": "Ohne Steuersatz",
                    "tax_amount": "19.00",
                    "gross_amount": "119.00",
                }
            ],
        )

        self.assertEqual((created, skipped), (1, 0))
        line = invoice.lines.get()
        self.assertEqual(line.net_amount, Decimal("100.00"))
        self.assertEqual(line.tax_amount, Decimal("19.00"))
        self.assertEqual(line.gross_amount, Decimal("119.00"))

    def test_net_amount_derived_from_quantity_and_unit_price(self):
        """Menge × Einzelpreis ist der letzte Ausweg, nicht der erste."""
        invoice = self._invoice()

        created, skipped = self._create_lines(
            invoice,
            [
                {
                    "position_no": 1,
                    "description": "Nur Menge und Einzelpreis",
                    "quantity": "3",
                    "unit_price": "12.3450",
                    "tax_rate": "19.00",
                }
            ],
        )

        self.assertEqual((created, skipped), (1, 0))
        line = invoice.lines.get()
        self.assertEqual(line.net_amount, Decimal("37.04"))

    def test_gross_takes_precedence_over_quantity_times_unit_price(self):
        """
        Ist ``unit_price`` brutto gefüllt, darf Menge × Preis nicht gewinnen.

        Genau das passiert im beobachteten Fehlerfall – der Bruttobetrag ist
        der Wert, der zum Rechnungsbetrag passen muss.
        """
        invoice = self._invoice()

        self._create_lines(
            invoice,
            [
                {
                    "position_no": 1,
                    "description": "Einzelpreis brutto",
                    "quantity": "1.000",
                    "unit_price": "119.9900",
                    "tax_rate": "19.00",
                    "gross_amount": "119.99",
                }
            ],
        )

        self.assertEqual(invoice.lines.get().net_amount, Decimal("100.83"))

    def test_explicit_net_amount_is_used_unchanged(self):
        invoice = self._invoice()

        self._create_lines(
            invoice,
            [
                {
                    "position_no": 1,
                    "description": "Netto direkt geliefert",
                    "net_amount": "100.00",
                    "tax_rate": "19.00",
                    "gross_amount": "150.00",
                }
            ],
        )

        line = invoice.lines.get()
        self.assertEqual(line.net_amount, Decimal("100.00"))
        self.assertEqual(line.gross_amount, Decimal("150.00"))

    def test_line_without_derivable_net_amount_is_skipped(self):
        """Nicht mit 0 speichern und nicht raten – überspringen und zählen."""
        invoice = self._invoice()

        created, skipped = self._create_lines(
            invoice,
            [{"position_no": 1, "description": "Sammelposition ohne Betrag"}],
        )

        self.assertEqual((created, skipped), (0, 1))
        self.assertEqual(invoice.lines.count(), 0)

    def test_zero_amount_line_is_kept(self):
        """Eine Gratis-/Rabattzeile mit Betrag 0 behält ihren Wert."""
        invoice = self._invoice()

        created, skipped = self._create_lines(
            invoice,
            [
                {
                    "position_no": 1,
                    "description": "Gratiszugabe",
                    "quantity": "0",
                    "unit_price": "0",
                    "net_amount": "0",
                    "tax_rate": "0",
                    "tax_amount": "0",
                    "gross_amount": "0",
                }
            ],
        )

        self.assertEqual((created, skipped), (1, 0))
        line = invoice.lines.get()
        self.assertEqual(line.net_amount, Decimal("0.00"))
        self.assertEqual(line.quantity, Decimal("0"))
        self.assertEqual(line.unit_price, Decimal("0"))
        self.assertEqual(line.tax_rate, Decimal("0.00"))
        self.assertEqual(line.gross_amount, Decimal("0.00"))

    def test_failing_line_does_not_abort_the_others(self):
        """Ein Datenbankfehler bei einer Position reißt den Import nicht mit."""
        from unittest.mock import patch

        from django.db import IntegrityError

        invoice = self._invoice()
        original_save = InvoiceInLine.save

        def failing_save(line_self, *args, **kwargs):
            if line_self.position_no == 2:
                raise IntegrityError("null value in column \"net_amount\"")
            return original_save(line_self, *args, **kwargs)

        with patch.object(InvoiceInLine, "save", failing_save):
            created, skipped = self._create_lines(
                invoice,
                [
                    {"position_no": 1, "description": "Gut 1", "net_amount": "10.00"},
                    {"position_no": 2, "description": "Kaputt", "net_amount": "20.00"},
                    {"position_no": 3, "description": "Gut 2", "net_amount": "30.00"},
                ],
            )

        self.assertEqual((created, skipped), (2, 1))
        self.assertEqual(
            sorted(invoice.lines.values_list("position_no", flat=True)), [1, 3]
        )

    def test_lines_gross_mismatch_is_reported(self):
        from lieferantenwesen.services import InvoiceInService

        invoice = self._invoice(gross_amount=Decimal("500.00"))
        self._create_lines(
            invoice,
            [{"position_no": 1, "description": "Einzige", "net_amount": "100.00"}],
        )

        self.assertEqual(
            InvoiceInService()._lines_gross_mismatch(invoice), Decimal("119.00")
        )

    def test_matching_lines_gross_is_not_reported(self):
        from lieferantenwesen.services import InvoiceInService

        invoice = self._invoice(gross_amount=Decimal("119.00"))
        self._create_lines(
            invoice,
            [{"position_no": 1, "description": "Einzige", "net_amount": "100.00"}],
        )

        self.assertIsNone(InvoiceInService()._lines_gross_mismatch(invoice))


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class InvoiceUploadWithBrokenLinesTest(TestCase):
    """Der PDF-Upload darf an einer einzelnen Position nicht scheitern."""

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="uploaduser", password="uploadpass", is_staff=True
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Upload Lieferant",
            strasse="Uploadstr. 1",
            plz="66666",
            ort="Uploadstadt",
            land="DE",
        )

    def _upload(self, dto):
        from unittest.mock import MagicMock, patch

        pdf = SimpleUploadedFile(
            "rechnung.pdf", b"%PDF-1.4 fake", content_type="application/pdf"
        )
        self.client.login(username="uploaduser", password="uploadpass")
        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance
            mock_instance.extract_invoice_data.return_value = dto
            return self.client.post(
                reverse("lieferantenwesen:invoice_upload_pdf"),
                {"pdf_file": pdf},
                follow=True,
            )

    def test_upload_with_position_without_net_amount_reaches_edit_form(self):
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        response = self._upload(
            InvoiceDataDTO(
                belegnummer="RE-2026-1206",
                belegdatum="2026-06-01",
                lieferant_name="Upload Lieferant",
                bruttobetrag="119.99",
                positionen=[
                    {
                        "position_no": 1,
                        "description": "IDO-3000 USB-C MULTIP DOCKING STATI",
                        "quantity": "1.000",
                        "unit_price": "119.9900",
                        "tax_rate": "19.00",
                        "gross_amount": "119.99",
                    }
                ],
            )
        )

        self.assertEqual(response.status_code, 200)
        invoice = InvoiceIn.objects.get(invoice_no="RE-2026-1206")
        self.assertRedirects(
            response,
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk}),
        )
        texts = [str(m) for m in response.context["messages"]]
        self.assertFalse(
            any("Fehler beim Verarbeiten" in text for text in texts), texts
        )
        self.assertEqual(invoice.lines.get().net_amount, Decimal("100.83"))

    def test_skipped_positions_are_reported_to_the_user(self):
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        response = self._upload(
            InvoiceDataDTO(
                belegnummer="RE-2026-1207",
                belegdatum="2026-06-01",
                lieferant_name="Upload Lieferant",
                positionen=[
                    {"position_no": 1, "description": "Gut", "net_amount": "10.00"},
                    {"position_no": 2, "description": "Ohne jeden Betrag"},
                ],
            )
        )

        invoice = InvoiceIn.objects.get(invoice_no="RE-2026-1207")
        self.assertEqual(invoice.lines.count(), 1)
        texts = [str(m) for m in response.context["messages"]]
        self.assertTrue(
            any("1 Position(en) konnten nicht" in text for text in texts), texts
        )

    def test_gross_mismatch_is_reported_to_the_user(self):
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        response = self._upload(
            InvoiceDataDTO(
                belegnummer="RE-2026-1208",
                belegdatum="2026-06-01",
                lieferant_name="Upload Lieferant",
                bruttobetrag="500.00",
                positionen=[
                    {"position_no": 1, "description": "Gut", "net_amount": "10.00"},
                ],
            )
        )

        texts = [str(m) for m in response.context["messages"]]
        self.assertTrue(
            any("Summe der Positionen" in text for text in texts), texts
        )


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class InvoicePdfViewTest(TestCase):
    """Test the authenticated inline PDF delivery view (invoice_pdf)."""

    MINIMAL_PDF = b"%PDF-1.4\n%%EOF"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.client = Client()
        self.staff_user = User.objects.create_user(
            username="pdfstaff", password="pdfpass", is_staff=True
        )
        self.outsider = User.objects.create_user(
            username="pdfoutsider", password="pdfpass"
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="PDF Test Lieferant",
            strasse="PDFstr. 1",
            plz="77777",
            ort="PDFstadt",
            land="DE",
        )
        self.invoice_without_pdf = InvoiceIn.objects.create(
            invoice_no="PDF-000",
            invoice_date=date(2026, 4, 1),
            supplier=self.supplier,
        )
        self.invoice_with_pdf = InvoiceIn.objects.create(
            invoice_no="PDF-001",
            invoice_date=date(2026, 4, 1),
            supplier=self.supplier,
            pdf_file=SimpleUploadedFile(
                "test_invoice.pdf", self.MINIMAL_PDF, content_type="application/pdf"
            ),
        )

    def test_pdf_requires_login(self):
        url = reverse("lieferantenwesen:invoice_pdf", kwargs={"pk": self.invoice_with_pdf.pk})
        response = self.client.get(url)
        self.assertRedirects(response, f"/login/?next={url}", fetch_redirect_response=False)

    def test_pdf_requires_lieferantenwesen_access(self):
        self.client.login(username="pdfoutsider", password="pdfpass")
        url = reverse("lieferantenwesen:invoice_pdf", kwargs={"pk": self.invoice_with_pdf.pk})
        response = self.client.get(url)
        self.assertNotEqual(response.status_code, 200)

    def test_pdf_streamed_inline_for_authorized_user(self):
        self.client.login(username="pdfstaff", password="pdfpass")
        url = reverse("lieferantenwesen:invoice_pdf", kwargs={"pk": self.invoice_with_pdf.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn("inline", response["Content-Disposition"])
        self.assertNotIn("attachment", response["Content-Disposition"])

    def test_pdf_sets_sameorigin_frame_header(self):
        self.client.login(username="pdfstaff", password="pdfpass")
        url = reverse("lieferantenwesen:invoice_pdf", kwargs={"pk": self.invoice_with_pdf.pk})
        response = self.client.get(url)
        self.assertEqual(response.get("X-Frame-Options"), "SAMEORIGIN")

    def test_pdf_404_when_no_file_attached(self):
        self.client.login(username="pdfstaff", password="pdfpass")
        url = reverse("lieferantenwesen:invoice_pdf", kwargs={"pk": self.invoice_without_pdf.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_detail_page_links_to_pdf_route_not_media_url(self):
        self.client.login(username="pdfstaff", password="pdfpass")
        detail_url = reverse(
            "lieferantenwesen:invoice_detail", kwargs={"pk": self.invoice_with_pdf.pk}
        )
        pdf_url = reverse(
            "lieferantenwesen:invoice_pdf", kwargs={"pk": self.invoice_with_pdf.pk}
        )
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, pdf_url)
        self.assertNotContains(response, self.invoice_with_pdf.pdf_file.url)

    def test_detail_page_shows_placeholder_without_pdf(self):
        self.client.login(username="pdfstaff", password="pdfpass")
        detail_url = reverse(
            "lieferantenwesen:invoice_detail", kwargs={"pk": self.invoice_without_pdf.pk}
        )
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Kein PDF hinterlegt")
        self.assertNotContains(response, "<iframe")

    def test_edit_page_shows_pdf_preview(self):
        self.client.login(username="pdfstaff", password="pdfpass")
        edit_url = reverse(
            "lieferantenwesen:invoice_edit", kwargs={"pk": self.invoice_with_pdf.pk}
        )
        pdf_url = reverse(
            "lieferantenwesen:invoice_pdf", kwargs={"pk": self.invoice_with_pdf.pk}
        )
        response = self.client.get(edit_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'src="{pdf_url}"')
        self.assertContains(response, "In neuem Tab öffnen")

    def test_edit_page_shows_placeholder_without_pdf(self):
        self.client.login(username="pdfstaff", password="pdfpass")
        edit_url = reverse(
            "lieferantenwesen:invoice_edit", kwargs={"pk": self.invoice_without_pdf.pk}
        )
        response = self.client.get(edit_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Kein PDF hinterlegt")
        self.assertNotContains(response, "<iframe")
        # Layout bleibt zweispaltig, damit die Breite nicht springt.
        self.assertContains(response, "col-lg-7")

    def test_create_page_has_no_pdf_preview(self):
        self.client.login(username="pdfstaff", password="pdfpass")
        response = self.client.get(reverse("lieferantenwesen:invoice_create"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Kein PDF hinterlegt")
        self.assertNotContains(response, "invoice-pdf-card")
        self.assertContains(response, "col-lg-9")


class InvoiceCostTypeFormTest(TestCase):
    """Cost types (Kostenart 1/2) must survive the create and edit forms."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="costuser", password="costpass", is_staff=True
        )
        self.client.login(username="costuser", password="costpass")
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Kostenart Lieferant",
            strasse="Kostenstr. 1",
            plz="44444",
            ort="Kostenstadt",
            land="DE",
        )
        self.company = Mandant.objects.create(
            name="Kostenart GmbH", adresse="Str. 1", plz="44444", ort="Kostenstadt",
        )
        self.main_a = Kostenart.objects.create(name="Instandhaltung")
        self.sub_a = Kostenart.objects.create(name="Heizung", parent=self.main_a)
        self.main_b = Kostenart.objects.create(name="Verwaltung")
        self.sub_b = Kostenart.objects.create(name="Porto", parent=self.main_b)
        self.main_without_children = Kostenart.objects.create(name="Sonstiges")

    def _post_data(self, **overrides):
        data = {
            "company": str(self.company.pk),
            "invoice_no": "RE-KA-001",
            "invoice_date": "2026-03-01",
            "supplier": str(self.supplier.pk),
            "currency": "EUR",
            "net_amount": "100.00",
            "tax_amount": "19.00",
            "gross_amount": "119.00",
            "payment_terms_text": "",
            "due_date": "",
            "payment_reference": "",
            "iban_from_invoice": "",
            "cost_type_main": str(self.main_a.pk),
            "cost_type_sub": str(self.sub_a.pk),
            "order": "",
            "status": "DRAFT",
            "approval_comment": "",
            "payment_date": "",
            "lines-TOTAL_FORMS": "0",
            "lines-INITIAL_FORMS": "0",
            "lines-MIN_NUM_FORMS": "0",
            "lines-MAX_NUM_FORMS": "1000",
        }
        data.update(overrides)
        return data

    def _make_invoice(self, **kwargs):
        defaults = dict(
            invoice_no="RE-KA-EDIT",
            invoice_date=date(2026, 3, 5),
            supplier=self.supplier,
            status="DRAFT",
        )
        defaults.update(kwargs)
        return InvoiceIn.objects.create(**defaults)

    # --- Saving -----------------------------------------------------------

    def test_create_saves_cost_types(self):
        response = self.client.post(
            reverse("lieferantenwesen:invoice_create"), self._post_data()
        )
        self.assertEqual(response.status_code, 302)
        invoice = InvoiceIn.objects.get(invoice_no="RE-KA-001")
        self.assertEqual(invoice.cost_type_main, self.main_a)
        self.assertEqual(invoice.cost_type_sub, self.sub_a)

    def test_detail_page_shows_saved_cost_types(self):
        self.client.post(
            reverse("lieferantenwesen:invoice_create"), self._post_data()
        )
        invoice = InvoiceIn.objects.get(invoice_no="RE-KA-001")
        response = self.client.get(
            reverse("lieferantenwesen:invoice_detail", kwargs={"pk": invoice.pk})
        )
        self.assertContains(response, "Instandhaltung")
        self.assertContains(response, "Heizung")

    def test_edit_saves_changed_cost_types(self):
        invoice = self._make_invoice(
            cost_type_main=self.main_a, cost_type_sub=self.sub_a
        )
        response = self.client.post(
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk}),
            self._post_data(
                invoice_no=invoice.invoice_no,
                cost_type_main=str(self.main_b.pk),
                cost_type_sub=str(self.sub_b.pk),
            ),
        )
        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        self.assertEqual(invoice.cost_type_main, self.main_b)
        self.assertEqual(invoice.cost_type_sub, self.sub_b)

    def test_edit_form_renders_payment_date(self):
        invoice = self._make_invoice(payment_date=date(2026, 3, 20))
        response = self.client.get(
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk})
        )
        self.assertContains(response, 'name="payment_date"')
        self.assertContains(response, "2026-03-20")

    def test_edit_keeps_existing_payment_date(self):
        """A round trip through the rendered form must not clear payment_date."""
        invoice = self._make_invoice(
            status="PAID", payment_date=date(2026, 3, 20)
        )
        form = InvoiceInForm(instance=invoice)
        data = self._post_data(
            invoice_no=invoice.invoice_no,
            status="PAID",
            payment_date=form["payment_date"].value().isoformat(),
            cost_type_main="",
            cost_type_sub="",
        )
        response = self.client.post(
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk}), data
        )
        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        self.assertEqual(invoice.payment_date, date(2026, 3, 20))

    def test_paid_invoice_without_payment_date_shows_visible_error(self):
        invoice = self._make_invoice()
        response = self.client.post(
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk}),
            self._post_data(
                invoice_no=invoice.invoice_no, status="PAID", payment_date=""
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "muss ein Zahlungsdatum angegeben werden")

    # --- Dependency between Kostenart 1 and Kostenart 2 -------------------

    def test_mismatched_combination_is_rejected_with_visible_error(self):
        response = self.client.post(
            reverse("lieferantenwesen:invoice_create"),
            self._post_data(
                cost_type_main=str(self.main_a.pk),
                cost_type_sub=str(self.sub_b.pk),
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(InvoiceIn.objects.filter(invoice_no="RE-KA-001").exists())
        self.assertContains(response, "Die Eingangsrechnung konnte nicht gespeichert werden")
        self.assertContains(
            response, "Die Unterkostenart muss zur gewählten Hauptkostenart gehören."
        )

    def test_sub_queryset_is_empty_without_main_cost_type(self):
        form = InvoiceInForm()
        self.assertEqual(list(form.fields["cost_type_sub"].queryset), [])
        self.assertEqual(
            form.fields["cost_type_sub"].widget.attrs.get("disabled"), "disabled"
        )

    def test_sub_queryset_is_limited_to_children_of_main(self):
        invoice = self._make_invoice(
            cost_type_main=self.main_a, cost_type_sub=self.sub_a
        )
        form = InvoiceInForm(instance=invoice)
        self.assertEqual(list(form.fields["cost_type_sub"].queryset), [self.sub_a])
        self.assertNotIn("disabled", form.fields["cost_type_sub"].widget.attrs)

    def test_sub_selection_accepted_when_main_changed_in_same_request(self):
        """The bound form derives the allowed children from the POST data."""
        invoice = self._make_invoice(
            cost_type_main=self.main_a, cost_type_sub=self.sub_a
        )
        form = InvoiceInForm(
            self._post_data(
                invoice_no=invoice.invoice_no,
                cost_type_main=str(self.main_b.pk),
                cost_type_sub=str(self.sub_b.pk),
            ),
            instance=invoice,
        )
        self.assertTrue(form.is_valid(), form.errors.as_text())

    def test_sub_queryset_ignores_invalid_main_id(self):
        form = InvoiceInForm(self._post_data(cost_type_main="abc", cost_type_sub=""))
        self.assertEqual(list(form.fields["cost_type_sub"].queryset), [])

    # --- Line cost types --------------------------------------------------

    def test_line_cost_types_can_be_saved(self):
        data = self._post_data(
            **{
                "lines-TOTAL_FORMS": "1",
                "lines-INITIAL_FORMS": "0",
                "lines-0-position_no": "1",
                "lines-0-description": "Heizungswartung",
                "lines-0-quantity": "1",
                "lines-0-unit": "Stk",
                "lines-0-unit_price": "100.00",
                "lines-0-net_amount": "100.00",
                "lines-0-tax_rate": "19.00",
                "lines-0-cost_type_main_line": str(self.main_b.pk),
                "lines-0-cost_type_sub_line": str(self.sub_b.pk),
            }
        )
        response = self.client.post(
            reverse("lieferantenwesen:invoice_create"), data
        )
        self.assertEqual(response.status_code, 302)
        line = InvoiceInLine.objects.get(invoice__invoice_no="RE-KA-001")
        self.assertEqual(line.cost_type_main_line, self.main_b)
        self.assertEqual(line.cost_type_sub_line, self.sub_b)

    def test_line_with_mismatched_cost_types_is_rejected(self):
        data = self._post_data(
            **{
                "lines-TOTAL_FORMS": "1",
                "lines-INITIAL_FORMS": "0",
                "lines-0-position_no": "1",
                "lines-0-description": "Heizungswartung",
                "lines-0-net_amount": "100.00",
                "lines-0-tax_rate": "19.00",
                "lines-0-cost_type_main_line": str(self.main_a.pk),
                "lines-0-cost_type_sub_line": str(self.sub_b.pk),
            }
        )
        response = self.client.post(
            reverse("lieferantenwesen:invoice_create"), data
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(InvoiceIn.objects.filter(invoice_no="RE-KA-001").exists())
        self.assertContains(
            response, "Kostenart 2 muss zur gewählten Kostenart 1 der Position gehören."
        )

    def test_form_template_contains_add_line_template_and_script(self):
        response = self.client.get(reverse("lieferantenwesen:invoice_create"))
        self.assertContains(response, 'id="empty-line-template"')
        self.assertContains(response, "id_lines-TOTAL_FORMS")
        self.assertContains(response, "ajax/get-kostenart2-options/")


class Kostenart2AjaxEndpointTest(TestCase):
    """The existing endpoint is reused for the incoming invoice form."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="ajaxuser", password="ajaxpass", is_staff=True
        )
        self.client.login(username="ajaxuser", password="ajaxpass")
        self.main = Kostenart.objects.create(name="Instandhaltung")
        self.sub = Kostenart.objects.create(name="Heizung", parent=self.main)
        self.childless = Kostenart.objects.create(name="Sonstiges")

    def test_returns_children_for_main_cost_type(self):
        response = self.client.get(
            reverse("auftragsverwaltung:ajax_get_kostenart2_options"),
            {"kostenart1_id": self.main.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["kostenarten"],
            [{"id": self.sub.pk, "name": "Heizung"}],
        )

    def test_returns_empty_list_for_main_cost_type_without_children(self):
        response = self.client.get(
            reverse("auftragsverwaltung:ajax_get_kostenart2_options"),
            {"kostenart1_id": self.childless.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["kostenarten"], [])

    def test_returns_empty_list_without_parameter(self):
        response = self.client.get(
            reverse("auftragsverwaltung:ajax_get_kostenart2_options")
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["kostenarten"], [])


class InvoiceCompanyAssignmentTest(TestCase):
    """Der Mandant entscheidet, in welchem DATEV-Buchungsstapel der Aufwand landet."""

    def setUp(self):
        self.company = Mandant.objects.create(
            name="Mandant A GmbH", adresse="Astr. 1", plz="11111", ort="A-Stadt",
        )
        self.other_company = Mandant.objects.create(
            name="Mandant B GmbH", adresse="Bstr. 1", plz="22222", ort="B-Stadt",
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Mandanten Lieferant",
            strasse="Lieferstr. 1",
            plz="33333",
            ort="Lieferstadt",
            land="DE",
        )

    def _make_invoice(self, **kwargs):
        defaults = dict(
            invoice_no="RE-MND-001",
            invoice_date=date(2026, 5, 1),
            supplier=self.supplier,
        )
        defaults.update(kwargs)
        return InvoiceIn.objects.create(**defaults)

    def _sales_document(self, company):
        from auftragsverwaltung.models import DocumentType, SalesDocument

        return SalesDocument.objects.create(
            company=company,
            document_type=DocumentType.objects.get(key="invoice"),
            number=f"AU-{company.pk}",
            status="DRAFT",
            issue_date=date(2026, 5, 1),
        )

    def _rental_object(self, mandant):
        from vermietung.models import MietObjekt

        standort = Adresse.objects.create(
            adressen_type="STANDORT",
            name=f"Standort {mandant.name}",
            strasse="Standortstr. 1",
            plz="33333",
            ort="Standortstadt",
        )
        return MietObjekt.objects.create(
            name=f"Objekt {mandant.name}",
            type="RAUM",
            standort=standort,
            mandant=mandant,
        )

    # --- Ableitung ---------------------------------------------------------

    def test_company_is_inherited_from_order(self):
        invoice = self._make_invoice(order=self._sales_document(self.company))
        self.assertEqual(invoice.company, self.company)

    def test_company_is_inherited_from_rental_object(self):
        invoice = self._make_invoice(rental_object=self._rental_object(self.company))
        self.assertEqual(invoice.company, self.company)

    def test_order_wins_over_rental_object(self):
        invoice = self._make_invoice(
            order=self._sales_document(self.company),
            rental_object=self._rental_object(self.other_company),
        )
        self.assertEqual(invoice.company, self.company)

    def test_existing_company_is_never_overwritten(self):
        invoice = self._make_invoice(
            company=self.other_company, order=self._sales_document(self.company),
        )
        self.assertEqual(invoice.company, self.other_company)

        invoice.rental_object = self._rental_object(self.company)
        invoice.save()
        invoice.refresh_from_db()
        self.assertEqual(invoice.company, self.other_company)

    def test_company_stays_empty_without_a_derivation_source(self):
        """Bei mehreren Mandanten wird nicht geraten."""
        self.assertIsNone(self._make_invoice().company)

    # --- Formular ----------------------------------------------------------

    def test_company_is_required_in_the_form(self):
        form = InvoiceInForm(
            {
                "invoice_no": "RE-MND-002",
                "invoice_date": "2026-05-01",
                "supplier": str(self.supplier.pk),
                "currency": "EUR",
                "status": "DRAFT",
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("company", form.errors)

    def test_single_company_is_preselected(self):
        self.other_company.delete()
        form = InvoiceInForm()
        self.assertEqual(form.fields["company"].initial, self.company.pk)

    def test_multiple_companies_are_not_preselected(self):
        form = InvoiceInForm()
        self.assertIsNone(form.fields["company"].initial)

    def test_existing_company_is_kept_when_editing(self):
        invoice = self._make_invoice(company=self.other_company)
        form = InvoiceInForm(instance=invoice)
        self.assertEqual(form["company"].value(), self.other_company.pk)


class InvoiceCompanyFrontendTest(TestCase):
    """Mandant in Liste, Filter und Detailseite"""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="mnduser", password="mndpass", is_staff=True
        )
        self.client.login(username="mnduser", password="mndpass")
        self.company = Mandant.objects.create(
            name="Sichtbar GmbH", adresse="Sichtstr. 1", plz="11111", ort="Sichtstadt",
        )
        self.other_company = Mandant.objects.create(
            name="Andere GmbH", adresse="Anderstr. 1", plz="22222", ort="Anderstadt",
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Frontend Lieferant",
            strasse="Frontstr. 1",
            plz="33333",
            ort="Frontstadt",
            land="DE",
        )
        self.own = InvoiceIn.objects.create(
            invoice_no="FE-A", invoice_date=date(2026, 6, 1),
            supplier=self.supplier, company=self.company,
        )
        self.foreign = InvoiceIn.objects.create(
            invoice_no="FE-B", invoice_date=date(2026, 6, 2),
            supplier=self.supplier, company=self.other_company,
        )
        self.orphan = InvoiceIn.objects.create(
            invoice_no="FE-NONE", invoice_date=date(2026, 6, 3),
            supplier=self.supplier,
        )

    def _numbers(self, response):
        return [inv.invoice_no for inv in response.context["page_obj"]]

    def test_list_shows_the_company(self):
        response = self.client.get(reverse("lieferantenwesen:invoice_list"))
        self.assertContains(response, "Sichtbar GmbH")

    def test_list_can_be_filtered_by_company(self):
        response = self.client.get(
            reverse("lieferantenwesen:invoice_list"), {"company": str(self.company.pk)}
        )
        self.assertEqual(self._numbers(response), ["FE-A"])

    def test_list_can_show_invoices_without_company(self):
        response = self.client.get(
            reverse("lieferantenwesen:invoice_list"), {"company": "NONE"}
        )
        self.assertEqual(self._numbers(response), ["FE-NONE"])

    def test_invalid_company_filter_is_ignored(self):
        response = self.client.get(
            reverse("lieferantenwesen:invoice_list"), {"company": "abc"}
        )
        self.assertEqual(len(self._numbers(response)), 3)
        self.assertEqual(response.context["company_filter"], "")

    def test_detail_shows_the_company(self):
        response = self.client.get(
            reverse("lieferantenwesen:invoice_detail", kwargs={"pk": self.own.pk})
        )
        self.assertContains(response, "Sichtbar GmbH")

    def test_detail_marks_a_missing_company(self):
        response = self.client.get(
            reverse("lieferantenwesen:invoice_detail", kwargs={"pk": self.orphan.pk})
        )
        self.assertContains(response, "Ohne Mandant")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class InvoicePdfUploadCompanyTest(TestCase):
    """Auch der PDF-Upload führt zu einer Rechnung mit Mandant."""

    MINIMAL_PDF = b"%PDF-1.4\n%%EOF"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="uploaduser", password="uploadpass", is_staff=True
        )
        self.client.login(username="uploaduser", password="uploadpass")
        self.company = Mandant.objects.create(
            name="Upload GmbH", adresse="Uploadstr. 1", plz="11111", ort="Uploadstadt",
        )

    def _upload(self):
        return self.client.post(
            reverse("lieferantenwesen:invoice_upload_pdf"),
            {
                "pdf_file": SimpleUploadedFile(
                    "upload.pdf", self.MINIMAL_PDF, content_type="application/pdf"
                )
            },
            follow=True,
        )

    def test_single_company_is_assigned_on_upload(self):
        self._upload()
        invoice = InvoiceIn.objects.latest("pk")
        self.assertEqual(invoice.company, self.company)

    def test_ambiguous_company_stays_open_and_is_flagged(self):
        Mandant.objects.create(
            name="Zweite GmbH", adresse="Zweitstr. 1", plz="22222", ort="Zweitstadt",
        )
        response = self._upload()

        invoice = InvoiceIn.objects.latest("pk")
        self.assertIsNone(invoice.company)
        self.assertContains(response, "kein Mandant zugeordnet")
        # Der Mandant lässt sich im Bearbeitungsformular nachpflegen.
        self.assertContains(response, 'name="company"')


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class InvoiceReceiptUploadTest(TestCase):
    """Der PDF-Beleg lässt sich im Erfassungsformular pflegen."""

    MINIMAL_PDF = b"%PDF-1.4\n%%EOF"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="beleguser", password="belegpass", is_staff=True
        )
        self.client.login(username="beleguser", password="belegpass")
        self.company = Mandant.objects.create(
            name="Beleg GmbH", adresse="Belegstr. 1", plz="55555", ort="Belegstadt",
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Beleg Lieferant",
            strasse="Belegstr. 2",
            plz="55555",
            ort="Belegstadt",
            land="DE",
        )

    # --- Helpers ----------------------------------------------------------

    def _post_data(self, **overrides):
        data = {
            "company": str(self.company.pk),
            "invoice_no": "RE-BELEG-001",
            "invoice_date": "2026-05-04",
            "supplier": str(self.supplier.pk),
            "currency": "EUR",
            "net_amount": "100.00",
            "tax_amount": "19.00",
            "gross_amount": "119.00",
            "payment_terms_text": "",
            "due_date": "",
            "payment_reference": "",
            "iban_from_invoice": "",
            "cost_type_main": "",
            "cost_type_sub": "",
            "order": "",
            "status": "DRAFT",
            "approval_comment": "",
            "payment_date": "",
            "lines-TOTAL_FORMS": "0",
            "lines-INITIAL_FORMS": "0",
            "lines-MIN_NUM_FORMS": "0",
            "lines-MAX_NUM_FORMS": "1000",
        }
        data.update(overrides)
        return data

    def _pdf(self, name="beleg.pdf", content_type="application/pdf"):
        return SimpleUploadedFile(name, self.MINIMAL_PDF, content_type=content_type)

    def _make_invoice(self, **kwargs):
        defaults = dict(
            invoice_no="RE-BELEG-001",
            invoice_date=date(2026, 5, 4),
            supplier=self.supplier,
            company=self.company,
            status="DRAFT",
        )
        defaults.update(kwargs)
        return InvoiceIn.objects.create(**defaults)

    # --- Template ---------------------------------------------------------

    def test_create_form_accepts_file_uploads(self):
        response = self.client.get(reverse("lieferantenwesen:invoice_create"))
        self.assertContains(response, 'enctype="multipart/form-data"')
        self.assertContains(response, 'name="pdf_file"')

    def test_edit_form_links_to_existing_receipt(self):
        invoice = self._make_invoice(pdf_file=self._pdf())
        response = self.client.get(
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk})
        )
        self.assertContains(response, "Hinterlegten Beleg ansehen")

    # --- Saving -----------------------------------------------------------

    def test_create_stores_uploaded_receipt(self):
        response = self.client.post(
            reverse("lieferantenwesen:invoice_create"),
            self._post_data(pdf_file=self._pdf()),
        )
        self.assertEqual(response.status_code, 302)
        invoice = InvoiceIn.objects.get(invoice_no="RE-BELEG-001")
        self.assertTrue(invoice.pdf_file)
        self.assertTrue(invoice.pdf_file.name.endswith(".pdf"))

        detail = self.client.get(
            reverse("lieferantenwesen:invoice_detail", kwargs={"pk": invoice.pk})
        )
        self.assertNotContains(detail, "Kein PDF hinterlegt")
        self.assertContains(
            detail,
            reverse("lieferantenwesen:invoice_pdf", kwargs={"pk": invoice.pk}),
        )

    def test_create_without_receipt_still_works(self):
        response = self.client.post(
            reverse("lieferantenwesen:invoice_create"), self._post_data()
        )
        self.assertEqual(response.status_code, 302)
        invoice = InvoiceIn.objects.get(invoice_no="RE-BELEG-001")
        self.assertFalse(invoice.pdf_file)

    def test_edit_can_add_missing_receipt(self):
        invoice = self._make_invoice()
        response = self.client.post(
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk}),
            self._post_data(pdf_file=self._pdf("nachgereicht.pdf")),
        )
        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        self.assertTrue(invoice.pdf_file)

    def test_edit_replaces_existing_receipt(self):
        invoice = self._make_invoice(pdf_file=self._pdf("alt.pdf"))
        old_name = invoice.pdf_file.name
        response = self.client.post(
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk}),
            self._post_data(pdf_file=self._pdf("neu.pdf")),
        )
        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        self.assertNotEqual(invoice.pdf_file.name, old_name)
        self.assertIn("neu", invoice.pdf_file.name)

    def test_edit_without_new_file_keeps_receipt(self):
        invoice = self._make_invoice(pdf_file=self._pdf("bleibt.pdf"))
        old_name = invoice.pdf_file.name
        response = self.client.post(
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk}),
            self._post_data(invoice_no="RE-BELEG-002"),
        )
        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        self.assertEqual(invoice.invoice_no, "RE-BELEG-002")
        self.assertEqual(invoice.pdf_file.name, old_name)

    def test_edit_can_clear_receipt(self):
        invoice = self._make_invoice(pdf_file=self._pdf("weg.pdf"))
        response = self.client.post(
            reverse("lieferantenwesen:invoice_edit", kwargs={"pk": invoice.pk}),
            self._post_data(**{"pdf_file-clear": "on"}),
        )
        self.assertEqual(response.status_code, 302)
        invoice.refresh_from_db()
        self.assertFalse(invoice.pdf_file)

    # --- Validation -------------------------------------------------------

    def test_non_pdf_upload_is_rejected(self):
        response = self.client.post(
            reverse("lieferantenwesen:invoice_create"),
            self._post_data(
                invoice_no="RE-BELEG-BAD",
                pdf_file=SimpleUploadedFile(
                    "beleg.txt", b"kein pdf", content_type="text/plain"
                ),
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(InvoiceIn.objects.filter(invoice_no="RE-BELEG-BAD").exists())
        self.assertContains(response, "Es sind nur PDF-Dateien erlaubt.")
        # Die übrigen Eingaben bleiben im Formular stehen.
        self.assertContains(response, 'value="RE-BELEG-BAD"')

    def test_pdf_extension_with_wrong_content_type_is_rejected(self):
        form = InvoiceInForm(
            data=self._post_data(),
            files={"pdf_file": self._pdf("beleg.pdf", content_type="text/plain")},
        )
        self.assertFalse(form.is_valid())
        self.assertIn("Es sind nur PDF-Dateien erlaubt.", form.errors["pdf_file"])

    def test_missing_content_type_falls_back_to_extension(self):
        upload = self._pdf()
        upload.content_type = ""
        form = InvoiceInForm(data=self._post_data(), files={"pdf_file": upload})
        self.assertTrue(form.is_valid(), form.errors)

    def test_oversized_pdf_is_rejected(self):
        upload = self._pdf("riesig.pdf")
        # Django's File erlaubt das Setzen der Größe – so bleibt der Test
        # schnell, ohne 50 MB im Speicher aufzubauen.
        upload.size = InvoiceInForm.pdf_max_bytes + 1
        form = InvoiceInForm(data=self._post_data(), files={"pdf_file": upload})
        self.assertFalse(form.is_valid())
        self.assertIn("Die Datei ist zu groß (max. 50 MB).", form.errors["pdf_file"])


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class OverlongExtractionValuesTest(TestCase):
    """
    Zu lange KI-Werte dürfen den PDF-Upload nicht sprengen.

    Die Belegerkennung liefert Freitexte in beliebiger Länge. Ohne Kürzung
    scheitert das INSERT auf PostgreSQL mit ``value too long for type
    character varying(n)`` und der komplette Upload geht verloren.
    """

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.user = User.objects.create_user(
            username="longuser", password="longpass", is_staff=True
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT",
            name="Lang Lieferant",
            strasse="Langstr. 1",
            plz="77777",
            ort="Langstadt",
            land="DE",
        )

    @staticmethod
    def _too_long(model, field_name, extra=50):
        """Wert, der die ``max_length`` des Feldes sicher überschreitet."""
        return "L" * (model._meta.get_field(field_name).max_length + extra)

    def _create(self, dto):
        from unittest.mock import patch, MagicMock
        from lieferantenwesen.services import InvoiceInService

        pdf = SimpleUploadedFile(
            "rechnung.pdf", b"%PDF-1.4 fake", content_type="application/pdf"
        )
        with patch("lieferantenwesen.services.CoreExtractor") as MockExtractor:
            mock_instance = MagicMock()
            MockExtractor.return_value = mock_instance
            mock_instance.extract_invoice_data.return_value = dto
            return InvoiceInService().create_from_pdf(pdf, user=self.user)

    def _assert_fits(self, instance, field_name):
        max_length = instance._meta.get_field(field_name).max_length
        self.assertLessEqual(len(getattr(instance, field_name)), max_length)

    def test_overlong_header_fields_are_truncated_and_invoice_is_saved(self):
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        terms = self._too_long(InvoiceIn, "payment_terms_text")
        invoice = self._create(
            InvoiceDataDTO(
                belegnummer="RE-2026-0815",
                belegdatum="2026-05-04",
                zahlungsbedingungen=terms,
                lieferant_name="Lang Lieferant",
            )
        )

        invoice.refresh_from_db()
        self._assert_fits(invoice, "payment_terms_text")
        self.assertTrue(terms.startswith(invoice.payment_terms_text))
        # Der Beleg bleibt erhalten – nur der Freitext ist gekürzt.
        self.assertEqual(invoice.invoice_date, date(2026, 5, 4))
        self.assertEqual(invoice.invoice_no, "RE-2026-0815")

    def test_overlong_invoice_number_is_truncated_per_field(self):
        """``belegnummer`` landet in zwei Feldern mit unterschiedlicher Länge."""
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        number = self._too_long(InvoiceIn, "payment_reference")
        invoice = self._create(
            InvoiceDataDTO(belegnummer=number, belegdatum="2026-05-04")
        )

        invoice.refresh_from_db()
        self._assert_fits(invoice, "invoice_no")
        self._assert_fits(invoice, "payment_reference")
        self.assertTrue(number.startswith(invoice.invoice_no))
        self.assertTrue(number.startswith(invoice.payment_reference))

    def test_overlong_reference_number_is_truncated(self):
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        invoice = self._create(
            InvoiceDataDTO(
                belegdatum="2026-05-04",
                referenznummer=self._too_long(InvoiceIn, "payment_reference"),
            )
        )

        invoice.refresh_from_db()
        self._assert_fits(invoice, "payment_reference")

    def test_overlong_line_item_values_are_truncated(self):
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        description = self._too_long(InvoiceInLine, "description")
        invoice = self._create(
            InvoiceDataDTO(
                belegnummer="RE-POS",
                belegdatum="2026-05-04",
                positionen=[
                    {
                        "position_no": 1,
                        "description": description,
                        "unit": self._too_long(InvoiceInLine, "unit"),
                        "quantity": "1",
                        "net_amount": "10.00",
                    }
                ],
            )
        )

        line = invoice.lines.get()
        self._assert_fits(line, "description")
        self._assert_fits(line, "unit")
        self.assertTrue(description.startswith(line.description))

    def test_overlong_supplier_data_is_truncated_on_creation(self):
        from lieferantenwesen.services import SupplierMatchService

        name = self._too_long(Adresse, "name")
        adresse, created = SupplierMatchService().find_or_create(
            name=name,
            street=self._too_long(Adresse, "strasse"),
            city=self._too_long(Adresse, "ort"),
            plz=self._too_long(Adresse, "plz"),
            land=self._too_long(Adresse, "land"),
        )

        self.assertTrue(created)
        for field in ("name", "strasse", "ort", "plz", "land"):
            self._assert_fits(adresse, field)
        self.assertTrue(name.startswith(adresse.name))


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class InvoiceDuplicateCheckTest(TestCase):
    """Dublettenprüfung: Datei sperren, Rechnungsnummer warnen."""

    PDF_A = b"%PDF-1.4\n%A-content%%EOF"
    PDF_B = b"%PDF-1.4\n%B-content%%EOF"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="dupuser", password="duppass", is_staff=True
        )
        self.client.login(username="dupuser", password="duppass")
        self.company = Mandant.objects.create(
            name="Dup GmbH", adresse="Dupstr. 1", plz="11111", ort="Dupstadt",
        )
        self.supplier = Adresse.objects.create(
            adressen_type="LIEFERANT", name="Dup Lieferant",
            strasse="Str. 1", plz="11111", ort="Stadt", land="DE",
        )
        self.other_supplier = Adresse.objects.create(
            adressen_type="LIEFERANT", name="Anderer Lieferant",
            strasse="Str. 2", plz="11111", ort="Stadt", land="DE",
        )

    def _make(self, no="RE-2026/001", supplier=None, **kw):
        defaults = dict(
            invoice_no=no, invoice_date=date(2026, 5, 4),
            supplier=supplier or self.supplier, company=self.company,
            status="DRAFT",
        )
        defaults.update(kw)
        return InvoiceIn.objects.create(**defaults)

    def _upload(self, content, name="a.pdf", dto=None):
        from unittest.mock import MagicMock, patch
        from core.services.ai.invoice_extraction import InvoiceDataDTO

        dto = dto or InvoiceDataDTO(
            belegnummer="RE-2026/001", belegdatum="2026-03-01",
            lieferant_name="Dup Lieferant",
        )
        with patch("lieferantenwesen.services.CoreExtractor") as Mock:
            inst = MagicMock()
            Mock.return_value = inst
            inst.extract_invoice_data.return_value = dto
            response = self.client.post(
                reverse("lieferantenwesen:invoice_upload_pdf"),
                {"pdf_file": SimpleUploadedFile(
                    name, content, content_type="application/pdf")},
                follow=True,
            )
            return response, inst

    def _msgs(self, response):
        return [str(m) for m in response.context["messages"]]

    # --- Datei-Dublette ---------------------------------------------------

    def test_same_file_is_rejected_without_ai_call(self):
        from core.models import AIJobsHistory

        self._upload(self.PDF_A)
        self.assertEqual(InvoiceIn.objects.count(), 1)
        jobs = AIJobsHistory.objects.count()

        response, extractor = self._upload(self.PDF_A, name="zweite.pdf")

        self.assertEqual(InvoiceIn.objects.count(), 1)
        extractor.extract_invoice_data.assert_not_called()
        self.assertEqual(AIJobsHistory.objects.count(), jobs)
        existing = InvoiceIn.objects.get()
        self.assertTrue(any(
            "bereits als Eingangsrechnung erfasst" in m
            and reverse("lieferantenwesen:invoice_detail", args=[existing.pk]) in m
            for m in self._msgs(response)
        ))

    def test_stored_file_is_intact_and_hash_saved(self):
        self._upload(self.PDF_A)
        invoice = InvoiceIn.objects.get()
        self.assertEqual(invoice.pdf_file.size, len(self.PDF_A))
        with invoice.pdf_file.open("rb") as fh:
            self.assertEqual(fh.read(), self.PDF_A)
        import hashlib
        self.assertEqual(invoice.pdf_sha256, hashlib.sha256(self.PDF_A).hexdigest())

    def test_find_duplicate_by_file_returns_oldest_and_rewinds(self):
        from lieferantenwesen.services import compute_pdf_sha256, find_duplicate_by_file

        sha = compute_pdf_sha256(SimpleUploadedFile("x.pdf", self.PDF_A))
        first = self._make(no="A", pdf_sha256=sha)
        self._make(no="B", pdf_sha256=sha)
        upload = SimpleUploadedFile("x.pdf", self.PDF_A)
        self.assertEqual(find_duplicate_by_file(upload), first)
        self.assertEqual(upload.read(), self.PDF_A)

    def test_invoice_without_pdf_creates_no_hash_match(self):
        self._make(no="A")
        invoice = self._make(no="B")
        self.assertEqual(invoice.pdf_sha256, "")
        from lieferantenwesen.services import _find_by_hash
        self.assertIsNone(_find_by_hash(""))

    # --- Rechnungsnummer --------------------------------------------------

    def test_other_file_same_number_warns_but_creates(self):
        existing = self._make(no="RE-2026/001")
        response, _ = self._upload(self.PDF_B)
        self.assertEqual(InvoiceIn.objects.count(), 2)
        self.assertTrue(any(
            "Mögliche Dublette" in m
            and reverse("lieferantenwesen:invoice_detail", args=[existing.pk]) in m
            for m in self._msgs(response)
        ))

    def test_same_number_other_supplier_no_match(self):
        from lieferantenwesen.services import find_invoice_no_duplicates

        self._make(no="RE-1", supplier=self.other_supplier)
        invoice = self._make(no="RE-1")
        self.assertFalse(find_invoice_no_duplicates(invoice).exists())

    def test_empty_number_is_no_duplicate(self):
        from lieferantenwesen.services import find_invoice_no_duplicates

        self._make(no="")
        invoice = self._make(no="  ")
        self.assertFalse(find_invoice_no_duplicates(invoice).exists())

    def test_case_and_whitespace_ignored_and_self_excluded(self):
        from lieferantenwesen.services import find_invoice_no_duplicates

        a = self._make(no="RE-2026/001", status="REJECTED")
        b = self._make(no="re-2026/001 ")
        self.assertEqual(list(find_invoice_no_duplicates(b)), [a])
        self.assertEqual(list(find_invoice_no_duplicates(a)), [b])

    def test_cross_company_found(self):
        from lieferantenwesen.services import find_invoice_no_duplicates

        other = Mandant.objects.create(
            name="Zweite GmbH", adresse="Z 1", plz="22222", ort="Z",
        )
        a = self._make(no="X-1", company=other)
        b = self._make(no="X-1")
        self.assertEqual(list(find_invoice_no_duplicates(b)), [a])

    def test_detail_page_shows_permanent_warning(self):
        a = self._make(no="X-1")
        b = self._make(no="x-1")
        response = self.client.get(
            reverse("lieferantenwesen:invoice_detail", args=[b.pk]))
        self.assertContains(response, "Mögliche Dublette")
        self.assertContains(
            response, reverse("lieferantenwesen:invoice_detail", args=[a.pk]))
        clean = self._make(no="Y-1")
        response = self.client.get(
            reverse("lieferantenwesen:invoice_detail", args=[clean.pk]))
        self.assertNotContains(response, "Mögliche Dublette")

    def test_manual_create_and_edit_warn(self):
        self._make(no="M-1")
        data = {
            "company": str(self.company.pk), "invoice_no": "M-1",
            "invoice_date": "2026-05-04", "supplier": str(self.supplier.pk),
            "currency": "EUR", "net_amount": "100.00", "tax_amount": "19.00",
            "gross_amount": "119.00", "status": "DRAFT",
            "lines-TOTAL_FORMS": "0", "lines-INITIAL_FORMS": "0",
            "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": "1000",
        }
        response = self.client.post(
            reverse("lieferantenwesen:invoice_create"), data, follow=True)
        self.assertTrue(any("Mögliche Dublette" in m for m in self._msgs(response)))
        new = InvoiceIn.objects.latest("pk")
        response = self.client.post(
            reverse("lieferantenwesen:invoice_edit", args=[new.pk]),
            data, follow=True)
        self.assertTrue(any("Mögliche Dublette" in m for m in self._msgs(response)))

    # --- Backfill ---------------------------------------------------------

    def test_backfill_command(self):
        from io import StringIO
        from django.core.files.base import ContentFile
        from django.core.management import call_command
        import hashlib

        a = self._make(no="A")
        a.pdf_file.save("a.pdf", ContentFile(self.PDF_A))
        b = self._make(no="B")
        b.pdf_file.save("b.pdf", ContentFile(self.PDF_A))
        gone = self._make(no="C")
        gone.pdf_file.save("c.pdf", ContentFile(self.PDF_B))
        os.remove(gone.pdf_file.path)
        InvoiceIn.objects.filter(pk__in=[a.pk, b.pk, gone.pk]).update(pdf_sha256="")
        self._make(no="D")  # ohne PDF

        out = StringIO()
        call_command("backfill_invoice_pdf_hashes", "--dry-run", stdout=out,
                     stderr=StringIO())
        self.assertIn("Datei-Dublette", out.getvalue())
        self.assertEqual(InvoiceIn.objects.exclude(pdf_sha256="").count(), 0)

        call_command("backfill_invoice_pdf_hashes", stdout=StringIO(),
                     stderr=StringIO())
        sha = hashlib.sha256(self.PDF_A).hexdigest()
        a.refresh_from_db(), b.refresh_from_db(), gone.refresh_from_db()
        self.assertEqual(a.pdf_sha256, sha)
        self.assertEqual(b.pdf_sha256, sha)
        self.assertEqual(gone.pdf_sha256, "")
        # idempotent
        call_command("backfill_invoice_pdf_hashes", stdout=StringIO(),
                     stderr=StringIO())
        a.refresh_from_db()
        self.assertEqual(a.pdf_sha256, sha)
