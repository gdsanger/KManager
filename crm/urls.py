from django.urls import path

from crm import views

app_name = 'crm'

urlpatterns = [
    path('', views.home, name='home'),
    path('produkte/', views.produkt_list, name='produkt_list'),
    path('produkte/neu/', views.produkt_create, name='produkt_create'),
    path('produkte/<int:pk>/bearbeiten/', views.produkt_edit, name='produkt_edit'),
    path('produkte/<int:pk>/loeschen/', views.produkt_delete, name='produkt_delete'),
]
