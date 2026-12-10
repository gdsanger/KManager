from django.contrib import admin

from crm.models import CrmBenutzerprofil, CrmProdukt, Lead


@admin.register(CrmBenutzerprofil)
class CrmBenutzerprofilAdmin(admin.ModelAdmin):
    list_display = ['user', 'erstellt_am', 'aktualisiert_am']
    search_fields = ['user__username']
    filter_horizontal = ['mandanten']


@admin.register(CrmProdukt)
class CrmProduktAdmin(admin.ModelAdmin):
    list_display = ['name', 'mandant', 'richtpreis', 'aktiv']
    list_filter = ['mandant', 'aktiv']
    search_fields = ['name']


@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ['titel', 'firma', 'mandant', 'status', 'wahrscheinlichkeit', 'volumen', 'verantwortlicher']
    list_filter = ['mandant', 'status', 'verantwortlicher']
    search_fields = ['titel', 'firma', 'nachname', 'email']
    filter_horizontal = ['produkte']
