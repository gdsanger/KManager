"""Unerwartete Exceptions dürfen keine Details in JSON-Antworten leaken."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class AjaxNoDetailLeakTest(TestCase):
    def setUp(self):
        User.objects.create_user(username='u', password='pw')
        self.client.login(username='u', password='pw')

    def test_search_customers_hides_exception_text(self):
        with patch('auftragsverwaltung.views.Adresse.objects') as mock_objects:
            mock_objects.filter.side_effect = RuntimeError('geheimes-detail')
            response = self.client.get(reverse('auftragsverwaltung:ajax_search_customers'), {'q': 'abc'})
        self.assertEqual(response.status_code, 500)
        self.assertNotIn('geheimes-detail', response.content.decode())
        self.assertIn('error', response.json())
