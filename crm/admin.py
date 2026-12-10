from django.contrib import admin

from crm.models import CrmBenutzerprofil


@admin.register(CrmBenutzerprofil)
class CrmBenutzerprofilAdmin(admin.ModelAdmin):
    list_display = ['user', 'erstellt_am', 'aktualisiert_am']
    search_fields = ['user__username']
    filter_horizontal = ['mandanten']
