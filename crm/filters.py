"""django-filter-Filter für das CRM."""
import django_filters
from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q

from crm.models import LEAD_QUELLEN, LEAD_STATUS, OFFENE_STATUS, Lead
from crm.permissions import crm_mandanten_fuer, user_is_crm_leitung

STATUS_FILTER_CHOICES = [('OFFEN', 'Nur offene')] + LEAD_STATUS


class LeadFilter(django_filters.FilterSet):
    q = django_filters.CharFilter(
        method='filter_suche', label='Suche',
        widget=forms.TextInput(attrs={'placeholder': 'Titel, Firma, Name, E-Mail'}),
    )
    mandant = django_filters.ModelChoiceFilter(
        queryset=lambda request: crm_mandanten_fuer(request.user),
        empty_label='Alle', label='Mandant',
    )
    status = django_filters.ChoiceFilter(
        choices=STATUS_FILTER_CHOICES, method='filter_status', empty_label='Alle', label='Status',
    )
    verantwortlicher = django_filters.ModelChoiceFilter(
        queryset=lambda request: get_user_model().objects.filter(
            crm_profil__mandanten__in=crm_mandanten_fuer(request.user),
        ).distinct().order_by('username'),
        empty_label='Alle', label='Verantwortlicher',
    )
    quelle = django_filters.ChoiceFilter(choices=LEAD_QUELLEN, empty_label='Alle', label='Quelle')

    class Meta:
        model = Lead
        fields = ['q', 'mandant', 'status', 'verantwortlicher', 'quelle']

    def __init__(self, data=None, *args, request=None, **kwargs):
        # Standard: nur offene Leads, solange der Status nicht explizit gewählt wurde.
        data = data.copy() if data is not None else {}
        if 'status' not in data:
            data['status'] = 'OFFEN'
        super().__init__(data, *args, request=request, **kwargs)
        for field in self.form.fields.values():
            field.widget.attrs.setdefault(
                'class', 'form-select' if isinstance(field.widget, forms.Select) else 'form-control',
            )
        if request is None or not user_is_crm_leitung(request.user):
            del self.filters['verantwortlicher']
            self.form.fields.pop('verantwortlicher', None)

    def filter_suche(self, queryset, name, value):
        value = (value or '').strip()
        if not value:
            return queryset
        return queryset.filter(
            Q(titel__icontains=value) | Q(firma__icontains=value) | Q(vorname__icontains=value)
            | Q(nachname__icontains=value) | Q(email__icontains=value)
        )

    def filter_status(self, queryset, name, value):
        if value == 'OFFEN':
            return queryset.filter(status__in=OFFENE_STATUS)
        return queryset.filter(status=value) if value else queryset
