"""个人技能及时间侧写的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class LearnerProfilesTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-kitchen-learner', {'code': 'LEARN-3', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-kitchen-learner', {'code': 'LEARN-3'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'LEARN-3', 'done': 'none', 'preferred': 'presentation', 'available_from': 500, 'available_until': 750, 'effort_limit': 8, 'max_units': 3, 'allows_practice': 1}
        payload['code'] = ' bad / internal '
        self.rejected('register-kitchen-learner', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-kitchen-learner')['items']), 1)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-kitchen-learner', {'code': 'LEARN-3', 'done': 'none', 'preferred': 'presentation', 'available_from': 500, 'available_until': 750, 'effort_limit': 8, 'max_units': 3, 'allows_practice': 1}, 'duplicate_code')
        history = self.call('revisions-kitchen-learner', {'code': 'LEARN-3'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'LEARN-3')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-kitchen-learner', {'code': 'LEARN-3', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-kitchen-learner', {'code': 'LEARN-3'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-kitchen-learner', {'code': 'LEARN-3', 'if_revision': 1})
        self.assertNotIn('LEARN-3', [row['code'] for row in self.call('browse-kitchen-learner')['items']])
        changes = self.call('revisions-kitchen-learner', {'code': 'LEARN-3'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-kitchen-learner', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-kitchen-learner', {'done': 'none'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'LEARN-3' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-kitchen-learner', {'code': 'LEARN-3', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-kitchen-learner', {'code': 'LEARN-3'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-kitchen-learner', {'code': 'LEARN-3', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-kitchen-learner', {'code': 'LEARN-3'})['revisions']), 1)

    def test_not_yet_completed_lesson_is_goal(self):
        result = self.call('learner-curriculum-state', {'code': 'LEARN-3', 'goals': 'S-DUO'})
        self.assertEqual(result['goals'], ['S-DUO'])

    def test_unknown_requested_skill_disallows_planning(self):
        result = self.call('learner-curriculum-state', {'code': 'LEARN-3', 'goals': 'S-OTHER'})
        self.assertEqual(result['status'], 'unknown_skill')
