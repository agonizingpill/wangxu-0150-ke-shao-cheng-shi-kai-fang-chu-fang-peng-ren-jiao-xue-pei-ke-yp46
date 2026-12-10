"""课堂单元排班的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class LessonSlotsTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-lesson-slot', {'code': 'K-01', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-lesson-slot', {'code': 'K-01'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'K-01', 'skill': 'S-TABLE', 'station': 'K-BLOCK', 'station_kind': 'prep-desk', 'starts': 530, 'ends': 570, 'enrolled': 2, 'limit_n': 5, 'coach': '开放课堂南班'}
        payload['code'] = ' bad / internal '
        self.rejected('register-lesson-slot', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-lesson-slot')['items']), 2)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-lesson-slot', {'code': 'K-01', 'skill': 'S-TABLE', 'station': 'K-BLOCK', 'station_kind': 'prep-desk', 'starts': 530, 'ends': 570, 'enrolled': 2, 'limit_n': 5, 'coach': '开放课堂南班'}, 'duplicate_code')
        history = self.call('revisions-lesson-slot', {'code': 'K-01'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'K-01')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-lesson-slot', {'code': 'K-01', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-lesson-slot', {'code': 'K-01'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-lesson-slot', {'code': 'K-01', 'if_revision': 1})
        self.assertNotIn('K-01', [row['code'] for row in self.call('browse-lesson-slot')['items']])
        changes = self.call('revisions-lesson-slot', {'code': 'K-01'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-lesson-slot', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-lesson-slot', {'skill': 'S-TABLE'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'K-01' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-lesson-slot', {'code': 'K-01', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-lesson-slot', {'code': 'K-01'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-lesson-slot', {'code': 'K-01', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-lesson-slot', {'code': 'K-01'})['revisions']), 1)

    def test_lesson_has_both_lecturer_and_desk_capacity(self):
        result = self.call('lesson-resource-check', {'code': 'K-01'})
        self.assertEqual(result['status'], 'selectable')
        self.assertEqual(result['remaining'], 3)

    def test_skill_successor_lists_prerequisite(self):
        result = self.call('lesson-resource-check', {'code': 'K-02'})
        self.assertEqual(result['depends'], ['S-TABLE'])
