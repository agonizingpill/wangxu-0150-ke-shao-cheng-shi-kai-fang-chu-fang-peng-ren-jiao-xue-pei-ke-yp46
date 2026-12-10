"""厨房配课请求的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class LearningPathsTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-learning-path', {'code': 'PATH-3', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-learning-path', {'code': 'PATH-3'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'PATH-3', 'learner': 'LEARN-3', 'goals': 'S-DUO', 'week': 'wk-50', 'between_minutes': 8, 'start_after': 500, 'must_finish': 730, 'advisor': '晚班报名组'}
        payload['code'] = ' bad / internal '
        self.rejected('register-learning-path', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-learning-path')['items']), 1)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-learning-path', {'code': 'PATH-3', 'learner': 'LEARN-3', 'goals': 'S-DUO', 'week': 'wk-50', 'between_minutes': 8, 'start_after': 500, 'must_finish': 730, 'advisor': '晚班报名组'}, 'duplicate_code')
        history = self.call('revisions-learning-path', {'code': 'PATH-3'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'PATH-3')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-learning-path', {'code': 'PATH-3', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-learning-path', {'code': 'PATH-3'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-learning-path', {'code': 'PATH-3', 'if_revision': 1})
        self.assertNotIn('PATH-3', [row['code'] for row in self.call('browse-learning-path')['items']])
        changes = self.call('revisions-learning-path', {'code': 'PATH-3'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-learning-path', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-learning-path', {'learner': 'LEARN-3'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'PATH-3' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-learning-path', {'code': 'PATH-3', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-learning-path', {'code': 'PATH-3'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-learning-path', {'code': 'PATH-3', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-learning-path', {'code': 'PATH-3'})['revisions']), 1)

    def test_stopped_station_removes_predecessor_and_successor(self):
        self.call('revise-station-block',{'code':'K-BLOCK','if_revision':1,'enabled':0})
        result = self.call('recommend-kitchen-path',{'code':'PATH-3'})
        self.assertEqual(result['status'],'seek_advisor')
        self.assertEqual(result['lessons'],[])
        self.assertEqual(result['missing'],['S-DUO'])

    def test_personal_history_can_remove_predecessor_from_schedule(self):
        self.call('revise-kitchen-learner',{'code':'LEARN-3','if_revision':1,'done':'S-TABLE'})
        result = self.call('recommend-kitchen-path',{'code':'PATH-3'})
        self.assertEqual([row['lesson'] for row in result['lessons']],['K-02'])
        self.assertEqual(result['profile_revision'],2)

    def test_overlapping_course_cannot_cover_requested_skill(self):
        self.call('revise-lesson-slot',{'code':'K-02','if_revision':1,'starts':560})
        result = self.call('recommend-kitchen-path',{'code':'PATH-3'})
        self.assertEqual(result['missing'],['S-DUO'])
        self.assertEqual(result['status'],'seek_advisor')

    def test_prerequisite_lesson_before_successor(self):
        result = self.call('recommend-kitchen-path', {'code': 'PATH-3'})
        self.assertEqual(result['status'], 'complete_path')
        self.assertEqual(result['missing'], [])
