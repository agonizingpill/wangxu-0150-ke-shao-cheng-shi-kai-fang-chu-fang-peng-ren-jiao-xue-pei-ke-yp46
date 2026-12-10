"""Execute each case against its own SQLite WAL store through the real dispatcher."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app import seed
from runtime.dispatch import invoke
from runtime.errors import BusinessError


class Scenario(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / 'case.sqlite3'
        seed(self.path)

    def call(self, command, payload=None, role='admin'):
        return invoke(command, payload or {}, role, self.path)

    def rejected(self, command, payload, code, role='admin'):
        with self.assertRaises(BusinessError) as raised:
            self.call(command, payload, role)
        self.assertEqual(raised.exception.code, code)
