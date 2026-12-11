"""Tests für die Mandanten-Zuordnung von Aktivitäten."""
import importlib
from datetime import date
from decimal import Decimal

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import Adresse, Mandant
from vermietung.forms import AktivitaetForm
from vermietung.models import Aktivitaet, MietObjekt, Vertrag
from vermietung.views import _get_mandant_for_aktivitaet

User = get_user_model()


def _mandant(name):
    return Mandant.objects.create(
        name=name, adresse='Str. 1', plz='12345', ort='Stadt', land='Deutschland'
    )


class AktivitaetMandantTestBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u', password='x')
        self.m1 = _mandant('Alpha')
        self.m2 = _mandant('Beta')
        self.standort = Adresse.objects.create(
            adressen_type='STANDORT', name='Standort', strasse='S 1',
            plz='12345', ort='Ort', land='Deutschland',
        )
        self.kunde = Adresse.objects.create(
            adressen_type='KUNDE', name='Kunde', strasse='K 1',
            plz='12345', ort='Ort', land='Deutschland',
        )
        self.mietobjekt = MietObjekt.objects.create(
            name='MO', type='RAUM', beschreibung='x', standort=self.standort,
            mietpreis=Decimal('100'), kaution=Decimal('300'), verfuegbar=True,
            mandant=self.m1,
        )
        self.vertrag = Vertrag.objects.create(
            mietobjekt=self.mietobjekt, mieter=self.kunde,
            start=date(2024, 1, 1), ende=date(2024, 12, 31),
            miete=Decimal('100'), kaution=Decimal('300'), status='active',
        )
        # Vertrag-Mandant abweichend vom Mietobjekt setzen
        Vertrag.objects.filter(pk=self.vertrag.pk).update(mandant=self.m2)
        self.vertrag.refresh_from_db()

    def make(self, **kw):
        return Aktivitaet.objects.create(titel='T', ersteller=self.user, **kw)


class MandantUebernahmeTest(AktivitaetMandantTestBase):
    def test_vertrag_hat_vorrang(self):
        a = self.make(vertrag=self.vertrag, mietobjekt=self.mietobjekt)
        self.assertEqual(a.mandant, self.m2)

    def test_mietobjekt(self):
        a = self.make(mietobjekt=self.mietobjekt)
        self.assertEqual(a.mandant, self.m1)

    def test_ohne_kontext_bleibt_leer(self):
        self.assertIsNone(self.make().mandant)

    def test_expliziter_mandant_wird_nicht_ueberschrieben(self):
        a = self.make(vertrag=self.vertrag, mandant=self.m1)
        self.assertEqual(a.mandant, self.m1)

    def test_serienkopie(self):
        a = self.make(mandant=self.m1, ist_serie=True, intervall_monate=1,
                      faellig_am=date(2025, 1, 1))
        a.status = 'ERLEDIGT'
        a.save()
        folge = Aktivitaet.objects.exclude(pk=a.pk).get()
        self.assertEqual(folge.mandant, self.m1)


class MandantStreamTest(AktivitaetMandantTestBase):
    def test_gesetzter_mandant_wird_verwendet(self):
        a = self.make(vertrag=self.vertrag)
        Aktivitaet.objects.filter(pk=a.pk).update(mandant=self.m1)
        a.refresh_from_db()
        self.assertEqual(_get_mandant_for_aktivitaet(a), self.m1)

    def test_fallback_auf_vertrag(self):
        a = self.make(vertrag=self.vertrag)
        a.mandant = None
        self.assertEqual(_get_mandant_for_aktivitaet(a), self.m2)


class MandantFormTest(AktivitaetMandantTestBase):
    def test_vorbelegung_vertrag(self):
        f = AktivitaetForm(context_type='vertrag', context_id=self.vertrag.pk)
        self.assertEqual(f['mandant'].value(), self.m2.pk)

    def test_vorbelegung_mietobjekt(self):
        f = AktivitaetForm(context_type='mietobjekt', context_id=self.mietobjekt.pk)
        self.assertEqual(f['mandant'].value(), self.m1.pk)

    def test_mehrere_mandanten_ohne_kontext_keine_vorbelegung(self):
        self.assertIsNone(AktivitaetForm()['mandant'].value())

    def test_genau_ein_mandant_wird_vorbelegt(self):
        Vertrag.objects.all().delete()
        MietObjekt.objects.all().delete()
        self.m2.delete()
        self.m1.refresh_from_db()
        self.assertEqual(AktivitaetForm()['mandant'].value(), self.m1.pk)

    def test_feld_optional_und_speichert(self):
        f = AktivitaetForm()
        self.assertFalse(f.fields['mandant'].required)
        data = {
            'titel': 'X', 'status': 'OFFEN', 'prioritaet': 'NORMAL',
            'ersteller': self.user.pk, 'mandant': self.m1.pk,
        }
        f = AktivitaetForm(data=data)
        self.assertTrue(f.is_valid(), f.errors)
        self.assertEqual(f.save().mandant, self.m1)


class MandantDatenmigrationTest(AktivitaetMandantTestBase):
    def run_migration(self):
        mod = importlib.import_module(
            'vermietung.migrations.0043_aktivitaet_mandant_daten'
        )
        mod.mandant_befuellen(apps, None)

    def test_mehrere_mandanten(self):
        a_v = self.make(vertrag=self.vertrag)
        a_m = self.make(mietobjekt=self.mietobjekt)
        a_0 = self.make()
        a_set = self.make(mandant=self.m2, mietobjekt=self.mietobjekt)
        Aktivitaet.objects.filter(pk__in=[a_v.pk, a_m.pk]).update(mandant=None)
        self.run_migration()
        for a in (a_v, a_m, a_0, a_set):
            a.refresh_from_db()
        self.assertEqual(a_v.mandant, self.m2)
        self.assertEqual(a_m.mandant, self.m1)
        self.assertIsNone(a_0.mandant)
        self.assertEqual(a_set.mandant, self.m2)

    def test_genau_ein_mandant(self):
        a_0 = self.make()
        Vertrag.objects.all().delete()
        MietObjekt.objects.all().delete()
        self.m2.delete()
        self.run_migration()
        a_0.refresh_from_db()
        self.assertEqual(a_0.mandant, self.m1)
