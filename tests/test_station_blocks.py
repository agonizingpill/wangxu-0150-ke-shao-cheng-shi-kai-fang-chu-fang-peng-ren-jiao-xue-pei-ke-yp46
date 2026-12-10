"""开放教具时段的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class StationBlocksTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-station-block', {'code': 'K-BLOCK', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-station-block', {'code': 'K-BLOCK'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'K-BLOCK', 'kind': 'prep-desk', 'opens': 480, 'closes': 800, 'capacity': 6, 'held': 1, 'enabled': 1, 'zone': '南班桌列'}
        payload['code'] = ' bad / internal '
        self.rejected('register-station-block', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-station-block')['items']), 2)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-station-block', {'code': 'K-BLOCK', 'kind': 'prep-desk', 'opens': 480, 'closes': 800, 'capacity': 6, 'held': 1, 'enabled': 1, 'zone': '南班桌列'}, 'duplicate_code')
        history = self.call('revisions-station-block', {'code': 'K-BLOCK'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'K-BLOCK')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-station-block', {'code': 'K-BLOCK', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-station-block', {'code': 'K-BLOCK'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-station-block', {'code': 'K-BLOCK', 'if_revision': 1})
        self.assertNotIn('K-BLOCK', [row['code'] for row in self.call('browse-station-block')['items']])
        changes = self.call('revisions-station-block', {'code': 'K-BLOCK'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-station-block', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-station-block', {'kind': 'prep-desk'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'K-BLOCK' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-station-block', {'code': 'K-BLOCK', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-station-block', {'code': 'K-BLOCK'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-station-block', {'code': 'K-BLOCK', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-station-block', {'code': 'K-BLOCK'})['revisions']), 1)

    def test_class_entirely_inside_capacity(self):
        result = self.call('teaching-station-slots', {'code': 'K-BLOCK', 'start': 500, 'end': 570})
        self.assertEqual(result['free'], 5)

    def test_station_does_not_cover_beyond_shift(self):
        result = self.call('teaching-station-slots', {'code': 'K-BLOCK', 'start': 500, 'end': 900})
        self.assertEqual(result['status'], 'no_station')
