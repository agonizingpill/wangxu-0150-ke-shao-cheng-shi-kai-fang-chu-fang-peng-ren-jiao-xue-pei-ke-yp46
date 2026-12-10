"""Cross-module operating scenario and dry-run contract."""
from app import demo
from domain.seed import sample
from runtime.storage import connect
from tests.setup_case import Scenario


class JourneyTests(Scenario):
    def test_failed_command_does_not_write_an_audit_event(self):
        label, command, role, body, expected = sample()['steps'][0]
        with connect(self.path) as conn:
            before = conn.execute('SELECT count(*) FROM service_events').fetchone()[0]
            self.rejected('unknown-command', body, 'business_rule', role)
            after = conn.execute('SELECT count(*) FROM service_events').fetchone()[0]
            self.assertEqual(after, before)
            self.call(command, body, role)
            events = conn.execute('SELECT operation, role FROM service_events ORDER BY id').fetchall()
            self.assertEqual([(row['operation'], row['role']) for row in events], [(command, role)])

    def test_cross_module_store_is_wal_and_foreign_keys_enabled(self):
        with connect(self.path) as conn:
            self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
            self.assertEqual(conn.execute('PRAGMA foreign_keys').fetchone()[0], 1)
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_structured_demo_completes(self):
        report = demo()
        self.assertEqual(len(report['transcript']), len(sample()['steps']))
        self.assertGreaterEqual(len(report['transcript']), 5)

    def test_operations_use_same_online_state(self):
        for label, command, role, body, expected in sample()['steps']:
            with self.subTest(stage=label):
                if 'error' in expected:
                    self.rejected(command, body, expected['error'], role)
                else:
                    response = self.call(command, body, role)
                    for field, value in expected.items():
                        self.assertEqual(response.get(field), value)
