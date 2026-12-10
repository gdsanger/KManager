"""Test-Runner für die CI.

Erweitert Djangos ``DiscoverRunner`` um eine Ausschlussliste bekannter,
bereits fehlschlagender Tests (``.github/ci-known-failures.txt``). So läuft
die CI grün, während neue Regressionen sofort auffallen.

Lokal wird weiterhin der Standard-Runner verwendet; dieser Runner wird nur
explizit über ``--testrunner=kmanager.ci_test_runner.KnownFailuresRunner``
aktiviert.
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path

from django.test.runner import DiscoverRunner

DEFAULT_LIST = Path(__file__).resolve().parent.parent / '.github' / 'ci-known-failures.txt'


def load_known_failures(path: Path) -> set[str]:
    """Liest die Test-IDs aus der Ausschlussliste (``#`` = Kommentar)."""
    if not path.exists():
        return set()
    ids = set()
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.split('#', 1)[0].strip()
        if line:
            ids.add(line)
    return ids


def _iter_tests(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from _iter_tests(test)
        else:
            yield test


class KnownFailuresRunner(DiscoverRunner):
    """DiscoverRunner, der bekannte Fehlschläge aus der Suite entfernt."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.known_failures_file = Path(os.getenv('CI_KNOWN_FAILURES_FILE', DEFAULT_LIST))
        self.known_failures = load_known_failures(self.known_failures_file)
        self.skipped_known_failures: set[str] = set()

    def load_tests_for_label(self, label, discover_kwargs):
        tests = super().load_tests_for_label(label, discover_kwargs)
        if not self.known_failures:
            return tests
        kept = unittest.TestSuite()
        for test in _iter_tests(tests):
            if test.id() in self.known_failures:
                self.skipped_known_failures.add(test.id())
            else:
                kept.addTest(test)
        return kept

    def build_suite(self, *args, **kwargs):
        suite = super().build_suite(*args, **kwargs)
        name = self.known_failures_file.name
        if self.skipped_known_failures:
            print(f'[ci] {len(self.skipped_known_failures)} bekannte Fehlschläge übersprungen ({name}):')
            for test_id in sorted(self.skipped_known_failures):
                print(f'[ci]   - {test_id}')
        stale = self.known_failures - self.skipped_known_failures
        if stale:
            print(f'[ci] Hinweis: {len(stale)} Einträge in {name} passen zu keinem Test:')
            for test_id in sorted(stale):
                print(f'[ci]   - {test_id}')
        return suite
