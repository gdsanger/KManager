from django import forms

from crm.models import CrmProdukt
from crm.permissions import crm_mandanten_fuer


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
