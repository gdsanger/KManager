from django.urls import path

from crm import views

app_name = 'crm'

urlpatterns = [
    path('', views.home, name='home'),
    path('produkte/', views.produkt_list, name='produkt_list'),
    path('produkte/neu/', views.produkt_create, name='produkt_create'),
    path('produkte/<int:pk>/bearbeiten/', views.produkt_edit, name='produkt_edit'),
    path('produkte/<int:pk>/loeschen/', views.produkt_delete, name='produkt_delete'),
    path('leads/', views.lead_list, name='lead_list'),
    path('leads/neu/', views.lead_create, name='lead_create'),
    path('leads/<int:pk>/', views.lead_detail, name='lead_detail'),
    path('leads/<int:pk>/bearbeiten/', views.lead_edit, name='lead_edit'),
    path('leads/<int:pk>/status/', views.lead_status, name='lead_status'),
    path('leads/<int:pk>/kunde-uebernehmen/', views.lead_kunde_uebernehmen, name='lead_kunde_uebernehmen'),
    path('leads/<int:pk>/kunde-verknuepfen/', views.lead_kunde_verknuepfen, name='lead_kunde_verknuepfen'),
    path('leads/<int:pk>/loeschen/', views.lead_delete, name='lead_delete'),
    path('leads/<int:pk>/kontakte/neu/', views.lead_kontakt_create, name='lead_kontakt_create'),
    path('leads/<int:pk>/kontakte/<int:kontakt_pk>/bearbeiten/', views.lead_kontakt_edit, name='lead_kontakt_edit'),
    path('leads/<int:pk>/kontakte/<int:kontakt_pk>/loeschen/', views.lead_kontakt_delete, name='lead_kontakt_delete'),
    path('leads/<int:pk>/wiedervorlagen/neu/', views.wiedervorlage_create, name='wiedervorlage_create'),
    path('leads/<int:pk>/wiedervorlagen/<int:wv_pk>/bearbeiten/', views.wiedervorlage_edit, name='wiedervorlage_edit'),
    path('leads/<int:pk>/wiedervorlagen/<int:wv_pk>/erledigt/', views.wiedervorlage_erledigt, name='wiedervorlage_erledigt'),
    path('leads/<int:pk>/wiedervorlagen/<int:wv_pk>/loeschen/', views.wiedervorlage_delete, name='wiedervorlage_delete'),
    path('leads/<int:pk>/dokumente/hochladen/', views.lead_dokument_upload, name='lead_dokument_upload'),
    path('leads/<int:pk>/dokumente/<int:dokument_pk>/download/', views.lead_dokument_download, name='lead_dokument_download'),
    path('leads/<int:pk>/dokumente/<int:dokument_pk>/vorschau/', views.lead_dokument_vorschau, name='lead_dokument_vorschau'),
    path('leads/<int:pk>/dokumente/<int:dokument_pk>/loeschen/', views.lead_dokument_delete, name='lead_dokument_delete'),
    path('wiedervorlagen/', views.wiedervorlage_list, name='wiedervorlage_list'),
]
