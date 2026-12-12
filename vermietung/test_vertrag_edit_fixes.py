"""
Tests for Vertrag edit fixes - verifying date field display and availability check fixes.
"""

from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth.models import User, Group
from datetime import date, timedelta
from decimal import Decimal
from core.models import Adresse
from vermietung.models import MietObjekt, Vertrag, VertragsObjekt
from vermietung.forms import VertragForm, VertragsObjektFormSet


def _formset_data(rows, initial=0):
    """Build POST data for VertragsObjektFormSet (prefix 'vertragsobjekte').

    Each row is a dict with 'mietobjekt' and optionally 'id' / 'vertrag'
    (existing rows), 'anzahl', 'preis', 'status'.
    """
    data = {
        'vertragsobjekte-TOTAL_FORMS': str(len(rows)),
        'vertragsobjekte-INITIAL_FORMS': str(initial),
        'vertragsobjekte-MIN_NUM_FORMS': '0',
        'vertragsobjekte-MAX_NUM_FORMS': '1000',
    }
    for i, row in enumerate(rows):
        prefix = f'vertragsobjekte-{i}-'
        for key in ('id', 'vertrag'):
            if key in row:
                data[prefix + key] = str(row[key])
        data[prefix + 'mietobjekt'] = str(row['mietobjekt'])
        data[prefix + 'anzahl'] = str(row.get('anzahl', 1))
        data[prefix + 'preis'] = str(row.get('preis', '500.00'))
        data[prefix + 'status'] = row.get('status', 'AKTIV')
    return data


class VertragEditFixesTestCase(TestCase):
    """Test case for verifying fixes to contract edit functionality."""
    
    def setUp(self):
        """Set up test data for all tests."""
        # Create a user with Vermietung access
        self.user = User.objects.create_user(
            username='testuser',
            password='testpass123',
            is_staff=False
        )
        # Create Vermietung group and add user to it
        self.vermietung_group = Group.objects.create(name='Vermietung')
        self.user.groups.add(self.vermietung_group)
        
        # Create test standort
        self.standort = Adresse.objects.create(
            adressen_type='STANDORT',
            name='Hauptstandort',
            strasse='Hauptstrasse 1',
            plz='12345',
            ort='Hauptstadt',
            land='Deutschland'
        )
        
        # Create test customer
        self.kunde1 = Adresse.objects.create(
            adressen_type='KUNDE',
            name='Max Mustermann',
            strasse='Musterstrasse 1',
            plz='12345',
            ort='Musterstadt',
            land='Deutschland',
            email='max@example.com'
        )
        
        # Create test mietobjekte
        self.mietobjekt1 = MietObjekt.objects.create(
            name='Büro 1',
            type='RAUM',
            beschreibung='Kleines Büro',
            standort=self.standort,
            mietpreis=Decimal('500.00'),
            kaution=Decimal('1500.00'),
            verfuegbar=True
        )
        
        self.mietobjekt2 = MietObjekt.objects.create(
            name='Büro 2',
            type='RAUM',
            beschreibung='Großes Büro',
            standort=self.standort,
            mietpreis=Decimal('800.00'),
            kaution=Decimal('2400.00'),
            verfuegbar=True
        )
        
        # Create test contract with VertragsObjekt
        self.vertrag1 = Vertrag.objects.create(
            mieter=self.kunde1,
            start=date(2024, 1, 1),
            ende=date(2024, 12, 31),
            miete=Decimal('500.00'),
            kaution=Decimal('1500.00'),
            status='active'
        )
        # Add mietobjekt1 to the contract via VertragsObjekt
        self.vertragsobjekt1 = VertragsObjekt.objects.create(
            vertrag=self.vertrag1,
            mietobjekt=self.mietobjekt1
        )
        # Update availability
        self.vertrag1.update_mietobjekte_availability()
        
    def test_date_fields_show_values_when_editing(self):
        """Test Fix 1: Date fields should display values when editing a contract."""
        self.client.login(username='testuser', password='testpass123')
        
        response = self.client.get(
            reverse('vermietung:vertrag_edit', args=[self.vertrag1.pk])
        )
        
        self.assertEqual(response.status_code, 200)
        
        # Check that the form contains the date values in YYYY-MM-DD format
        # The HTML input type="date" requires this format
        self.assertContains(response, '2024-01-01')
        self.assertContains(response, '2024-12-31')
        
    def test_form_date_widget_has_correct_format(self):
        """Test that the VertragForm date widgets have the correct format attribute."""
        form = VertragForm(instance=self.vertrag1)
        
        # Check that start and ende widgets have format specified
        start_widget = form.fields['start'].widget
        ende_widget = form.fields['ende'].widget
        
        # DateInput widgets should have format set to '%Y-%m-%d'
        self.assertEqual(start_widget.format, '%Y-%m-%d')
        self.assertEqual(ende_widget.format, '%Y-%m-%d')
        
    def test_can_save_contract_without_changing_mietobjekte(self):
        """Test Fix 2: Should be able to save contract without changing assigned rental objects."""
        self.client.login(username='testuser', password='testpass123')
        
        # Manually mark mietobjekt1 as unavailable to simulate it being in an active contract
        MietObjekt.objects.filter(pk=self.mietobjekt1.pk).update(verfuegbar=False)
        self.mietobjekt1.refresh_from_db()
        
        # The mietobjekt should be marked as unavailable
        self.assertFalse(self.mietobjekt1.verfuegbar)
        
        # But we should still be able to save the contract with the same mietobjekt
        data = {
            'mieter': self.kunde1.pk,
            'start': '2024-01-01',
            'ende': '2024-12-31',
            'miete': '550.00',  # Changed rent
            'kaution': '1500.00',
            'status': 'active',
            'umsatzsteuer_satz': '19',
        }
        # Same object already assigned (unchanged existing formset row)
        data.update(_formset_data([{
            'id': self.vertragsobjekt1.pk,
            'vertrag': self.vertrag1.pk,
            'mietobjekt': self.mietobjekt1.pk,
            'preis': '550.00',  # Miete is recalculated from the rows
        }], initial=1))
        
        response = self.client.post(
            reverse('vermietung:vertrag_edit', args=[self.vertrag1.pk]),
            data
        )
        
        # Should redirect to detail page (successful save)
        self.assertEqual(response.status_code, 302)
        
        # Check that contract was updated
        self.vertrag1.refresh_from_db()
        self.assertEqual(self.vertrag1.miete, Decimal('550.00'))
        
    def test_cannot_add_unavailable_mietobjekt_to_contract(self):
        """Test Fix 2: Should still prevent adding a truly unavailable rental object."""
        self.client.login(username='testuser', password='testpass123')
        
        # Another contract that occupies all units of mietobjekt2 today
        today = date.today()
        vertrag2 = Vertrag.objects.create(
            mieter=self.kunde1,
            start=today - timedelta(days=30),
            miete=Decimal('800.00'),
            kaution=Decimal('2400.00'),
            status='active'
        )
        VertragsObjekt.objects.create(
            vertrag=vertrag2,
            mietobjekt=self.mietobjekt2,
            anzahl=self.mietobjekt2.verfuegbare_einheiten,
        )
        
        # Try to add mietobjekt2 to vertrag1 as a second formset row (should fail)
        data = {
            'mieter': self.kunde1.pk,
            'start': '2024-01-01',
            'ende': '2024-12-31',
            'miete': '500.00',
            'kaution': '1500.00',
            'status': 'active',
            'umsatzsteuer_satz': '19',
        }
        data.update(_formset_data([
            {
                'id': self.vertragsobjekt1.pk,
                'vertrag': self.vertrag1.pk,
                'mietobjekt': self.mietobjekt1.pk,
            },
            {'mietobjekt': self.mietobjekt2.pk},  # Adding unavailable object
        ], initial=1))
        
        response = self.client.post(
            reverse('vermietung:vertrag_edit', args=[self.vertrag1.pk]),
            data
        )
        
        # Should show form with error about insufficient units
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Nicht genügend Einheiten verfügbar')
        self.assertFalse(
            VertragsObjekt.objects.filter(
                vertrag=self.vertrag1, mietobjekt=self.mietobjekt2
            ).exists()
        )
        
    def test_form_validation_excludes_current_contract_mietobjekte(self):
        """Test that form validation excludes current contract's objects from availability check."""
        # Manually mark mietobjekt1 as unavailable to simulate it being in an active contract
        MietObjekt.objects.filter(pk=self.mietobjekt1.pk).update(verfuegbar=False)
        self.mietobjekt1.refresh_from_db()
        
        # mietobjekt1 is unavailable
        self.assertFalse(self.mietobjekt1.verfuegbar)
        
        # Create form for editing vertrag1
        data = {
            'mieter': self.kunde1.pk,
            'start': date(2024, 1, 1),
            'ende': date(2024, 12, 31),
            'miete': Decimal('500.00'),
            'kaution': Decimal('1500.00'),
            'status': 'active',
            'umsatzsteuer_satz': '19',
        }
        form = VertragForm(data, instance=self.vertrag1)
        
        # Form should be valid because we're keeping the same object
        self.assertTrue(form.is_valid(), f"Form errors: {form.errors}")
        
        # The contract's own mietobjekt must not count as unavailable in the formset
        formset = VertragsObjektFormSet(
            _formset_data([{
                'id': self.vertragsobjekt1.pk,
                'vertrag': self.vertrag1.pk,
                'mietobjekt': self.mietobjekt1.pk,
            }], initial=1),
            instance=self.vertrag1,
        )
        self.assertTrue(formset.is_valid(), f"Formset errors: {formset.errors}")
