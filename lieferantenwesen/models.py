"""
Lieferantenwesen – Incoming invoice management.

This module provides:
- InvoiceIn: incoming invoice with approval workflow
- InvoiceInLine: line items for incoming invoices

Note: Suppliers are managed via core.Adresse with adressen_type='LIEFERANT'
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models


# ---------------------------------------------------------------------------
# Workflow status choices
# ---------------------------------------------------------------------------

INVOICE_IN_STATUS = [
    ('DRAFT', 'Entwurf'),
    ('EXTRACTED', 'Extrahiert'),
    ('IN_REVIEW', 'In Prüfung'),
    ('APPROVED', 'Freigegeben'),
    ('REJECTED', 'Abgelehnt'),
    ('PAID', 'Bezahlt'),
]

# Status mapping for migration from vermietung.Eingangsrechnung
VERMIETUNG_STATUS_MAPPING = {
    'NEU': 'DRAFT',
    'PRUEFUNG': 'IN_REVIEW',
    'OFFEN': 'APPROVED',
    'KLAERUNG': 'IN_REVIEW',
    'BEZAHLT': 'PAID',
}

# Status des DATEV-Buchungsstapel-Exports. Bewusst identisch zu
# finanzen.OutgoingInvoiceJournalEntry.EXPORT_STATUS_CHOICES, damit Ein- und
# Ausgangsseite im Export gleich behandelt werden können.
EXPORT_STATUS_CHOICES = [
    ('OPEN', 'Offen'),
    ('EXPORTED', 'Exportiert'),
    ('ERROR', 'Fehler'),
]

# Status, ab denen eine Eingangsrechnung buchungsreif ist. Nicht freigegebene
# Rechnungen gehören nicht in den Buchungsstapel.
EXPORTABLE_STATUSES = ('APPROVED', 'PAID')


# ---------------------------------------------------------------------------
# InvoiceIn model
# ---------------------------------------------------------------------------

class InvoiceIn(models.Model):
    """Incoming invoice (Eingangsrechnung) with approval workflow."""

    # --- Header data ---
    company = models.ForeignKey(
        "core.Mandant",
        on_delete=models.PROTECT,
        related_name="incoming_invoices",
        null=True,
        blank=True,
        verbose_name="Mandant",
        help_text=(
            "Mandant, zu dem der Aufwand gehört. Steuert die Auswahl im "
            "DATEV-Buchungsstapel."
        ),
    )
    invoice_no = models.CharField(
        max_length=100, verbose_name="Rechnungsnummer"
    )
    invoice_date = models.DateField(verbose_name="Rechnungsdatum")
    supplier = models.ForeignKey(
        "core.Adresse",
        on_delete=models.PROTECT,
        related_name="invoices_lieferantenwesen",
        limit_choices_to={"adressen_type": "LIEFERANT"},
        verbose_name="Lieferant",
    )
    currency = models.CharField(
        max_length=3, default="EUR", verbose_name="Währung"
    )

    # --- Amounts ---
    net_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Nettobetrag",
    )
    tax_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Umsatzsteuer",
    )
    gross_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Bruttobetrag",
    )
    tax_rate_summary = models.JSONField(
        null=True, blank=True, verbose_name="Steuersatz-Zusammenfassung"
    )

    # --- Payment data ---
    payment_terms_text = models.CharField(
        max_length=200, blank=True, default="", verbose_name="Zahlungsbedingungen"
    )
    due_date = models.DateField(
        null=True, blank=True, verbose_name="Fälligkeit"
    )
    payment_reference = models.CharField(
        max_length=200, blank=True, default="", verbose_name="Verwendungszweck"
    )
    iban_from_invoice = models.CharField(
        max_length=34, blank=True, default="", verbose_name="IBAN (aus Rechnung)"
    )

    # --- Cost assignment ---
    cost_type_main = models.ForeignKey(
        "core.Kostenart",
        on_delete=models.PROTECT,
        related_name="invoicein_main",
        null=True,
        blank=True,
        limit_choices_to={"parent__isnull": True},
        verbose_name="Hauptkostenart",
    )
    cost_type_sub = models.ForeignKey(
        "core.Kostenart",
        on_delete=models.PROTECT,
        related_name="invoicein_sub",
        null=True,
        blank=True,
        limit_choices_to={"parent__isnull": False},
        verbose_name="Unterkostenart",
    )
    order = models.ForeignKey(
        "auftragsverwaltung.SalesDocument",
        on_delete=models.SET_NULL,
        related_name="incoming_invoices",
        null=True,
        blank=True,
        verbose_name="Auftrag",
        help_text="Optionale Zuordnung zu einem Auftrag (Controlling / Rentabilität)",
    )

    # --- Rental-specific fields (from vermietung.Eingangsrechnung) ---
    rental_object = models.ForeignKey(
        "vermietung.MietObjekt",
        on_delete=models.PROTECT,
        related_name="invoices_in",
        null=True,
        blank=True,
        verbose_name="Mietobjekt",
        help_text="Zuordnung zu einem Mietobjekt (für Vermietungs-Kontext)",
    )
    service_period_from = models.DateField(
        null=True,
        blank=True,
        verbose_name="Leistungszeitraum von",
    )
    service_period_to = models.DateField(
        null=True,
        blank=True,
        verbose_name="Leistungszeitraum bis",
    )
    subject = models.CharField(
        max_length=200,
        blank=True,
        default="",
        verbose_name="Betreff",
    )
    reference_number = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name="Referenznummer",
    )
    notes = models.TextField(
        blank=True,
        default="",
        verbose_name="Notizen",
    )
    payment_date = models.DateField(
        null=True,
        blank=True,
        verbose_name="Zahlungsdatum",
    )
    allocable_to_tenants = models.BooleanField(
        default=True,
        verbose_name="Umlagefähig",
        help_text="Kann auf Mieter umgelegt werden",
    )

    # --- PDF file ---
    pdf_file = models.FileField(
        upload_to="lieferantenwesen/invoices/",
        null=True,
        blank=True,
        verbose_name="PDF-Datei",
    )
    pdf_sha256 = models.CharField(
        max_length=64,
        blank=True,
        default="",
        db_index=True,
        verbose_name="PDF-Fingerabdruck",
        help_text="SHA-256 der hochgeladenen Datei; dient der Dublettenerkennung beim Import.",
    )

    # --- Workflow ---
    status = models.CharField(
        max_length=20,
        choices=INVOICE_IN_STATUS,
        default="DRAFT",
        verbose_name="Status",
    )
    approval_comment = models.TextField(
        blank=True, default="", verbose_name="Freigabe-Kommentar"
    )

    expense_account = models.CharField(
        max_length=20,
        blank=True,
        default="",
        verbose_name="Aufwandskonto (Snapshot)",
        help_text=(
            "Bei der Freigabe aus der Kostenart aufgelöstes Aufwandskonto; wird "
            "vom DATEV-Export verwendet und ändert sich nicht mit späterer "
            "Stammdatenpflege."
        ),
    )

    # --- DATEV-Export-Tracking ---
    export_status = models.CharField(
        max_length=20,
        choices=EXPORT_STATUS_CHOICES,
        default="OPEN",
        verbose_name="Export-Status",
        help_text="Status des DATEV-Buchungsstapel-Exports",
    )
    exported_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Exportiert am",
        help_text="Zeitpunkt des letzten erfolgreichen Exports",
    )
    export_batch_id = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name="Export-Batch-ID",
        help_text="ID der Export-Charge des letzten Exports",
    )

    # --- Audit fields ---
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Erstellt am")
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoicein_created",
        verbose_name="Erstellt von",
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Geändert am")
    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoicein_updated",
        verbose_name="Geändert von",
    )
    approved_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Freigegeben am"
    )
    approved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoicein_approved",
        verbose_name="Freigegeben von",
    )
    rejected_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Abgelehnt am"
    )
    rejected_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoicein_rejected",
        verbose_name="Abgelehnt von",
    )

    class Meta:
        verbose_name = "Eingangsrechnung"
        verbose_name_plural = "Eingangsrechnungen"
        ordering = ["-invoice_date", "-created_at"]
        indexes = [
            # Deckt die Auswahl des Buchungsstapels ab (Zeitraum + Freigabe).
            models.Index(fields=["invoice_date", "status"]),
            models.Index(fields=["export_status"]),
            # Der Buchungsstapel wird immer je Mandant erzeugt.
            models.Index(fields=["company"]),
        ]

    def __str__(self):
        return f"{self.invoice_no} – {self.supplier} – {self.invoice_date}"

    def save(self, *args, **kwargs):
        """Mandanten aus Auftrag bzw. Mietobjekt ableiten, wenn er fehlt."""
        self._inherit_company()
        super().save(*args, **kwargs)

    def _inherit_company(self):
        """
        Fehlenden Mandanten aus der fachlichen Zuordnung übernehmen.

        Reihenfolge: Auftrag vor Mietobjekt – der Auftrag ist die konkretere
        Zuordnung. Ein bereits gesetzter Mandant wird **nie** überschrieben:
        Eine manuelle Zuordnung ist eine bewusste Entscheidung, und ein still
        umgehängter Aufwand wäre ein Buchungsfehler, den niemand bemerkt.
        (Gleiches Vorgehen wie bei ``vermietung.Vertrag``.)
        """
        if self.company_id:
            return
        if self.order_id and self.order.company_id:
            self.company_id = self.order.company_id
        elif self.rental_object_id and self.rental_object.mandant_id:
            self.company_id = self.rental_object.mandant_id

    def clean(self):
        super().clean()
        errors = {}
        # Validate supplier is a LIEFERANT
        if self.supplier and self.supplier.adressen_type != "LIEFERANT":
            errors["supplier"] = (
                "Die gewählte Adresse muss vom Typ 'LIEFERANT' sein."
            )
        # Sub cost type must belong to the selected main cost type
        if self.cost_type_sub and self.cost_type_main:
            if self.cost_type_sub.parent_id != self.cost_type_main_id:
                errors["cost_type_sub"] = (
                    "Die Unterkostenart muss zur gewählten Hauptkostenart gehören."
                )
        # Service period validation
        if self.service_period_from and self.service_period_to:
            if self.service_period_from > self.service_period_to:
                errors["service_period_to"] = (
                    "Leistungszeitraum bis muss nach dem Von-Datum liegen."
                )
        # Payment date validation
        if self.status == "PAID" and not self.payment_date:
            errors["payment_date"] = (
                'Bei Status "Bezahlt" muss ein Zahlungsdatum angegeben werden.'
            )
        if errors:
            raise ValidationError(errors)

    def get_status_display_class(self):
        """Return Bootstrap badge colour class for current status."""
        mapping = {
            "DRAFT": "secondary",
            "EXTRACTED": "info",
            "IN_REVIEW": "warning",
            "APPROVED": "success",
            "REJECTED": "danger",
            "PAID": "success",
        }
        return mapping.get(self.status, "secondary")

    @property
    def is_approved_for_payment(self):
        """Return True when invoice is approved for payment."""
        return self.status == "APPROVED"

    @property
    def is_paid(self):
        """Return True when invoice is paid."""
        return self.status == "PAID"

    def mark_as_paid(self, payment_date=None):
        """Mark invoice as paid with the given payment date."""
        from django.utils import timezone
        self.status = "PAID"
        self.payment_date = payment_date or timezone.now().date()
        self.save()


# ---------------------------------------------------------------------------
# InvoiceInLine model
# ---------------------------------------------------------------------------

class InvoiceInLine(models.Model):
    """Line item (position) for an incoming invoice."""

    invoice = models.ForeignKey(
        InvoiceIn,
        on_delete=models.CASCADE,
        related_name="lines",
        verbose_name="Rechnung",
    )
    position_no = models.PositiveSmallIntegerField(
        default=1, verbose_name="Position"
    )
    description = models.CharField(
        max_length=500, verbose_name="Beschreibung"
    )
    quantity = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
        verbose_name="Menge",
    )
    unit = models.CharField(
        max_length=50, blank=True, default="", verbose_name="Einheit"
    )
    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        verbose_name="Einzelpreis",
    )
    net_amount = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="Nettobetrag"
    )
    tax_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("19.00"),
        verbose_name="Steuersatz (%)",
    )
    tax_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Umsatzsteuer",
    )
    gross_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Bruttobetrag",
    )

    # --- Cost type allocation (from vermietung.EingangsrechnungAufteilung) ---
    cost_type_main_line = models.ForeignKey(
        "core.Kostenart",
        on_delete=models.PROTECT,
        related_name="invoiceinline_main",
        null=True,
        blank=True,
        limit_choices_to={"parent__isnull": True},
        verbose_name="Kostenart 1 (Hauptkostenart)",
    )
    cost_type_sub_line = models.ForeignKey(
        "core.Kostenart",
        on_delete=models.PROTECT,
        related_name="invoiceinline_sub",
        null=True,
        blank=True,
        limit_choices_to={"parent__isnull": False},
        verbose_name="Kostenart 2 (Unterkostenart)",
    )
    expense_account = models.CharField(
        max_length=20,
        blank=True,
        default="",
        verbose_name="Aufwandskonto (Snapshot)",
        help_text=(
            "Bei der Freigabe aus der Kostenart aufgelöstes Aufwandskonto; wird "
            "vom DATEV-Export verwendet und ändert sich nicht mit späterer "
            "Stammdatenpflege."
        ),
    )

    class Meta:
        verbose_name = "Rechnungsposition"
        verbose_name_plural = "Rechnungspositionen"
        ordering = ["position_no"]

    def __str__(self):
        return f"Pos. {self.position_no}: {self.description}"

    def clean(self):
        """Validate line item fields."""
        super().clean()
        errors = {}
        # Validate cost_type_sub_line belongs to cost_type_main_line
        if self.cost_type_sub_line and self.cost_type_main_line:
            if self.cost_type_sub_line.parent_id != self.cost_type_main_line.pk:
                errors["cost_type_sub_line"] = (
                    f'Kostenart 2 "{self.cost_type_sub_line.name}" muss zur '
                    f'Hauptkostenart "{self.cost_type_main_line.name}" gehören.'
                )
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        """Auto-calculate tax_amount and gross_amount if not set."""
        if self.net_amount is not None and self.tax_rate is not None:
            if self.tax_amount is None:
                self.tax_amount = (
                    self.net_amount * self.tax_rate / Decimal("100")
                ).quantize(Decimal("0.01"))
            if self.gross_amount is None:
                self.gross_amount = self.net_amount + (self.tax_amount or Decimal("0"))
        super().save(*args, **kwargs)
