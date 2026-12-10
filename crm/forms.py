import bleach
from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q

from vermietung.models import Aktivitaet

from crm.models import STATUS_WAHRSCHEINLICHKEIT, CrmProdukt, Lead, LeadKontakt
from crm.permissions import (
    crm_benutzer_fuer_mandant, crm_mandanten_fuer, user_is_crm_leitung,
)


class CrmProduktForm(forms.ModelForm):
    """Formular für Produkte/Dienstleistungen; Mandant auf eigene beschränkt."""

    class Meta:
        model = CrmProdukt
        fields = ['mandant', 'name', 'beschreibung', 'richtpreis', 'aktiv']
        widgets = {
            'mandant': forms.Select(attrs={'class': 'form-select'}),
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'beschreibung': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
            'richtpreis': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'aktiv': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        mandanten = crm_mandanten_fuer(user)
        self.fields['mandant'].queryset = mandanten
        if not self.instance.pk and mandanten.count() == 1:
            self.fields['mandant'].initial = mandanten.first().pk

    def validate_unique(self):
        # Constraint-Fehler (mandant+name) als Formularfehler am Namen melden.
        mandant = self.cleaned_data.get('mandant')
        name = self.cleaned_data.get('name')
        if mandant and name:
            qs = CrmProdukt.objects.filter(mandant=mandant, name=name)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error('name', 'Für diesen Mandanten existiert bereits ein Produkt mit diesem Namen.')
                return
        super().validate_unique()


class LeadForm(forms.ModelForm):
    """Formular zum Erfassen/Bearbeiten von Leads (alle Textfelder sind reiner Text)."""

    class Meta:
        model = Lead
        fields = [
            'mandant', 'titel', 'status', 'wahrscheinlichkeit', 'volumen',
            'erwartetes_abschlussdatum', 'verlustgrund', 'quelle',
            'firma', 'anrede', 'vorname', 'nachname', 'position',
            'email', 'telefon', 'mobil', 'website',
            'strasse', 'plz', 'ort', 'land',
            'produkte', 'verantwortlicher', 'beschreibung',
        ]
        widgets = {
            'erwartetes_abschlussdatum': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'verlustgrund': forms.Textarea(attrs={'rows': 3}),
            'beschreibung': forms.Textarea(attrs={'rows': 5}),
            'produkte': forms.CheckboxSelectMultiple,
            'wahrscheinlichkeit': forms.NumberInput(attrs={'min': 0, 'max': 100}),
            'volumen': forms.NumberInput(attrs={'step': '0.01', 'min': '0'}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.ist_leitung = user_is_crm_leitung(user)

        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxSelectMultiple):
                continue
            css = 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'
            field.widget.attrs.setdefault('class', css)

        mandanten = crm_mandanten_fuer(user)
        self.fields['mandant'].queryset = mandanten
        einziger_mandant = mandanten.first() if mandanten.count() == 1 else None
        if einziger_mandant is not None:
            self.fields['mandant'].widget = forms.HiddenInput()
            self.fields['mandant'].required = False
            self.fields['mandant'].initial = einziger_mandant.pk
        self.einziger_mandant = einziger_mandant

        self.fields['wahrscheinlichkeit'].required = False
        if not self.instance.pk:
            self.fields['status'].initial = 'NEU'
            self.fields['wahrscheinlichkeit'].initial = STATUS_WAHRSCHEINLICHKEIT['NEU']

        mandant = self._aktueller_mandant(mandanten)

        # Produkte: aktive des Mandanten (zugeordnete inaktive bleiben sichtbar).
        produkte = CrmProdukt.objects.filter(mandant__in=mandanten)
        if mandant is not None:
            produkte = produkte.filter(mandant=mandant)
        aktiv = Q(aktiv=True)
        if self.instance.pk:
            aktiv |= Q(pk__in=self.instance.produkte.values('pk'))
        self.fields['produkte'].queryset = produkte.filter(aktiv).select_related('mandant')
        self.fields['produkte'].required = False
        if einziger_mandant is None:
            self.fields['produkte'].label_from_instance = lambda p: f'{p.name} ({p.mandant})'

        # Verantwortlicher: nur CRM-Leitung darf wählen.
        if self.ist_leitung:
            if mandant is not None:
                benutzer = crm_benutzer_fuer_mandant(mandant)
            else:
                benutzer = get_user_model().objects.filter(
                    is_active=True,
                    groups__name__in=['CRM', 'CRM-Leitung'],
                    crm_profil__mandanten__in=mandanten,
                ).distinct()
            ist_pk = self.instance.verantwortlicher_id if self.instance.pk else None
            filt = Q(pk__in=benutzer.values('pk')) | Q(pk=user.pk)
            if ist_pk:
                filt |= Q(pk=ist_pk)
            self.fields['verantwortlicher'].queryset = get_user_model().objects.filter(filt).order_by('username')
            self.fields['verantwortlicher'].initial = user.pk
        else:
            del self.fields['verantwortlicher']

    def _aktueller_mandant(self, mandanten):
        """Mandant aus POST-Daten, Instanz oder (einziger) Vorgabe; None wenn unbekannt."""
        if self.is_bound:
            wert = self.data.get(self.add_prefix('mandant'))
            if wert and str(wert).isdigit():
                return mandanten.filter(pk=int(wert)).first()
        if self.instance.pk:
            return self.instance.mandant
        return self.einziger_mandant

    def clean_mandant(self):
        mandant = self.cleaned_data.get('mandant') or self.einziger_mandant
        if mandant is None:
            raise forms.ValidationError('Bitte einen Mandanten wählen.')
        return mandant

    def clean(self):
        cleaned = super().clean()
        mandant = cleaned.get('mandant')
        produkte = cleaned.get('produkte')
        if mandant and produkte:
            if any(p.mandant_id != mandant.pk for p in produkte):
                self.add_error('produkte', 'Alle Produkte müssen zum gewählten Mandanten gehören.')
        verantwortlicher = cleaned.get('verantwortlicher')
        if mandant and verantwortlicher and self.ist_leitung:
            unveraendert = self.instance.pk and verantwortlicher.pk == self.instance.verantwortlicher_id
            if not unveraendert and not crm_benutzer_fuer_mandant(mandant).filter(pk=verantwortlicher.pk).exists():
                self.add_error('verantwortlicher', 'Dieser Benutzer hat keinen CRM-Zugriff auf den Mandanten.')
        return cleaned

    def _post_clean(self):
        # Mandant muss vor der Modellvalidierung (Instanz) gesetzt sein, falls ausgeblendet.
        if 'mandant' in self.cleaned_data:
            self.instance.mandant = self.cleaned_data['mandant']
        super()._post_clean()

    def save(self, commit=True):
        lead = super().save(commit=False)
        if not self.ist_leitung:
            # Normale Benutzer: Verantwortlicher ist immer der angemeldete Benutzer (bei Neuanlage)
            # bzw. bleibt unverändert.
            if not lead.pk:
                lead.verantwortlicher = self.user
        elif not lead.verantwortlicher_id:
            lead.verantwortlicher = self.user
        if not lead.pk:
            lead.erstellt_von = self.user
        if commit:
            lead.save()
            self.save_m2m()
        return lead


class LeadKontaktForm(forms.ModelForm):
    """Formular für Einträge im Kontaktverlauf (reiner Text)."""

    datum = forms.DateTimeField(
        label='Zeitpunkt',
        widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
        input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%dT%H:%M:%S', '%d.%m.%Y %H:%M'],
    )

    class Meta:
        model = LeadKontakt
        fields = ['art', 'datum', 'betreff', 'notiz']
        widgets = {'notiz': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for feld in self.fields.values():
            feld.widget.attrs.setdefault(
                'class', 'form-select' if isinstance(feld.widget, forms.Select) else 'form-control',
            )
        if not self.is_bound:
            from django.utils import timezone
            wert = self.instance.datum if self.instance.pk else timezone.now()
            self.initial['datum'] = timezone.localtime(wert).strftime('%Y-%m-%dT%H:%M')


class WiedervorlageForm(forms.ModelForm):
    """
    Wiedervorlage an einem Lead (technisch eine ``vermietung.Aktivitaet`` mit Lead-Kontext).

    Normale CRM-Benutzer können nur sich selbst zuweisen (Feld entfällt, serverseitig
    erzwungen); CRM-Leitung wählt aus den CRM-Benutzern des Lead-Mandanten.
    """

    faellig_am = forms.DateField(
        label='Fällig am',
        required=True,
        widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
    )

    class Meta:
        model = Aktivitaet
        fields = ['titel', 'faellig_am', 'beschreibung', 'prioritaet', 'assigned_user']
        widgets = {'beschreibung': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, lead, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.lead = lead
        self.user = user
        self.ist_leitung = user_is_crm_leitung(user)

        if self.ist_leitung:
            filt = Q(pk__in=crm_benutzer_fuer_mandant(lead.mandant).values('pk'))
            if self.instance.pk and self.instance.assigned_user_id:
                filt |= Q(pk=self.instance.assigned_user_id)
            self.fields['assigned_user'].queryset = get_user_model().objects.filter(filt).order_by('username')
            self.fields['assigned_user'].required = False
            self.fields['assigned_user'].empty_label = None
            if not self.instance.pk:
                self.fields['assigned_user'].initial = lead.verantwortlicher_id or user.pk
        else:
            del self.fields['assigned_user']

        for feld in self.fields.values():
            feld.widget.attrs.setdefault(
                'class', 'form-select' if isinstance(feld.widget, forms.Select) else 'form-control',
            )

        # CRM-Kontext serverseitig festlegen (nie aus Benutzereingaben).
        self.instance.lead = lead

    def clean_beschreibung(self):
        return bleach.clean(self.cleaned_data.get('beschreibung', ''), tags=[], strip=True)

    def save(self, commit=True):
        wv = super().save(commit=False)
        wv.lead = self.lead
        wv.privat = False
        wv.ist_serie = False
        wv.mietobjekt = wv.vertrag = wv.kunde = wv.assigned_supplier = wv.bereich = None
        if not wv.pk:
            wv.ersteller = self.user
        if not self.ist_leitung:
            # Normale Benutzer: Neuanlage immer auf sich selbst, Bearbeitung ändert die Zuweisung nicht.
            if not wv.pk:
                wv.assigned_user = self.user
        elif not wv.assigned_user_id:
            wv.assigned_user = self.lead.verantwortlicher or self.user
        if commit:
            wv.save()
        return wv


MAX_DATEIEN_PRO_UPLOAD = 20


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """FileField, das mehrere Dateien annimmt und eine Liste zurückgibt."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('widget', MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_file_clean = super().clean
        if isinstance(data, (list, tuple)):
            return [single_file_clean(d, initial) for d in data]
        return [single_file_clean(data, initial)]


class LeadDokumentUploadForm(forms.Form):
    """Upload mehrerer Dokumente an einen Lead; Typ/Größe prüft das Dokument-Modell je Datei."""

    dateien = MultipleFileField(
        label='Dateien',
        widget=MultipleFileInput(attrs={
            'class': 'form-control',
            'accept': '.pdf,.png,.jpg,.jpeg,.gif,.docx,.webp',
        }),
    )
    beschreibung = forms.CharField(
        label='Beschreibung', required=False, max_length=255,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )

    def clean_dateien(self):
        dateien = self.cleaned_data['dateien']
        if len(dateien) > MAX_DATEIEN_PRO_UPLOAD:
            raise forms.ValidationError(
                f'Es können höchstens {MAX_DATEIEN_PRO_UPLOAD} Dateien auf einmal hochgeladen werden.'
            )
        return dateien

    def clean_beschreibung(self):
        return bleach.clean(self.cleaned_data.get('beschreibung', ''), tags=[], strip=True)


class KundeUebernehmenForm(forms.Form):
    """Anschrift für die Kundenübernahme; alle Felder sind bei Adresse Pflicht."""

    strasse = forms.CharField(max_length=200, label='Straße')
    plz = forms.CharField(max_length=10, label='PLZ')
    ort = forms.CharField(max_length=100, label='Ort')
    land = forms.CharField(max_length=100, label='Land')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'


class DashboardFilterForm(forms.Form):
    """GET-Filter des CRM-Dashboards (Mandant, Verantwortlicher, Jahr)."""

    mandant = forms.ModelChoiceField(
        queryset=None, required=False, empty_label='Alle Mandanten', label='Mandant',
    )
    verantwortlicher = forms.ModelChoiceField(
        queryset=None, required=False, empty_label='Alle', label='Verantwortlicher',
    )
    jahr = forms.IntegerField(required=False, min_value=2000, max_value=2100, label='Jahr')

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        mandanten = crm_mandanten_fuer(user)
        self.fields['mandant'].queryset = mandanten
        self.mandant_sichtbar = mandanten.count() > 1
        self.ist_leitung = user_is_crm_leitung(user)
        if self.ist_leitung:
            self.fields['verantwortlicher'].queryset = get_user_model().objects.filter(
                is_active=True,
                groups__name__in=['CRM', 'CRM-Leitung'],
                crm_profil__mandanten__in=mandanten,
            ).distinct().order_by('username')
        else:
            del self.fields['verantwortlicher']
        if not self.mandant_sichtbar:
            del self.fields['mandant']
        for field in self.fields.values():
            field.widget.attrs.setdefault(
                'class', 'form-select' if isinstance(field.widget, forms.Select) else 'form-control',
            )

    def gueltige_werte(self):
        """Gültige Filterwerte; ungültige/fremde Werte werden ignoriert."""
        werte = {'mandant': None, 'verantwortlicher': None, 'jahr': None}
        if self.is_bound:
            self.is_valid()
            for name in werte:
                if name in self.fields:
                    werte[name] = self.cleaned_data.get(name)
        return werte
