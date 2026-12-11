"""Hilfsfunktionen für Fehlerantworten in AJAX-/API-Views."""
from django.http import JsonResponse

DEFAULT_SERVER_ERROR_MESSAGE = 'Ein interner Fehler ist aufgetreten.'


def json_server_error(logger, message=DEFAULT_SERVER_ERROR_MESSAGE, *, key='error', extra_keys=None, status=500):
    """
    Loggt die aktuell behandelte Exception samt Traceback und liefert eine
    ``JsonResponse`` mit einer generischen Meldung (ohne interne Details).

    Muss innerhalb eines ``except``-Blocks aufgerufen werden.

    ``key`` ist der Schlüssel der Meldung (``error`` bzw. ``errors``),
    ``extra_keys`` ergänzt weitere Schlüssel, z. B. ``{'success': False}`` – so bleibt das Format
    für das bestehende Frontend-JavaScript unverändert.
    """
    logger.exception(message)
    payload = {key: message}
    if extra_keys:
        payload.update(extra_keys)
    return JsonResponse(payload, status=status)
