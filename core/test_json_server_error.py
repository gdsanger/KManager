"""Tests für core.http_errors.json_server_error und den Schutz vor Detail-Leaks."""
import json
import logging
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.http_errors import json_server_error

User = get_user_model()


class JsonServerErrorHelperTest(TestCase):
    def test_returns_generic_message_and_logs_traceback(self):
        logger = logging.getLogger('core.test_json_server_error')
        try:
            raise RuntimeError('geheimes-detail')
        except RuntimeError:
            with self.assertLogs(logger, level='ERROR') as cm:
                response = json_server_error(logger, 'Fehler.', extra_keys={'success': False})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(json.loads(response.content), {'error': 'Fehler.', 'success': False})
        self.assertNotIn('geheimes-detail', response.content.decode())
        self.assertIsNotNone(cm.records[0].exc_info)

    def test_custom_key_and_status(self):
        try:
            raise RuntimeError('x')
        except RuntimeError:
            response = json_server_error(logging.getLogger(__name__), key='errors', status=200)
        self.assertEqual(response.status_code, 200)
        self.assertIn('errors', json.loads(response.content))


class ItemGroupSaveNoLeakTest(TestCase):
    def setUp(self):
        User.objects.create_user(username='u', password='pw', is_staff=True, is_superuser=True)
        self.client.login(username='u', password='pw')

    def test_unexpected_error_hides_details(self):
        with patch('core.views.ItemGroup.save', side_effect=RuntimeError('geheimes-detail')), \
                patch('core.views.ItemGroup.full_clean'):
            response = self.client.post(reverse('item_group_save'), {
                'code': 'X1', 'name': 'Test', 'group_type': 'MAIN',
            })
        self.assertNotIn('geheimes-detail', response.content.decode())
        self.assertFalse(json.loads(response.content)['success'])
