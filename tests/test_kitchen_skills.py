"""课堂技能前置图的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class KitchenSkillsTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-kitchen-skill', {'code': 'S-TABLE', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-kitchen-skill', {'code': 'S-TABLE'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'S-TABLE', 'category': 'preparation', 'label': '工作台分区识读', 'requires': 'none', 'effort': 2, 'classroom': 'practice', 'valid_group': 'weeknight'}
        payload['code'] = ' bad / internal '
        self.rejected('register-kitchen-skill', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-kitchen-skill')['items']), 2)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-kitchen-skill', {'code': 'S-TABLE', 'category': 'preparation', 'label': '工作台分区识读', 'requires': 'none', 'effort': 2, 'classroom': 'practice', 'valid_group': 'weeknight'}, 'duplicate_code')
        history = self.call('revisions-kitchen-skill', {'code': 'S-TABLE'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'S-TABLE')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-kitchen-skill', {'code': 'S-TABLE', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-kitchen-skill', {'code': 'S-TABLE'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-kitchen-skill', {'code': 'S-TABLE', 'if_revision': 1})
        self.assertNotIn('S-TABLE', [row['code'] for row in self.call('browse-kitchen-skill')['items']])
        changes = self.call('revisions-kitchen-skill', {'code': 'S-TABLE'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-kitchen-skill', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-kitchen-skill', {'category': 'preparation'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'S-TABLE' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-kitchen-skill', {'code': 'S-TABLE', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-kitchen-skill', {'code': 'S-TABLE'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-kitchen-skill', {'code': 'S-TABLE', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-kitchen-skill', {'code': 'S-TABLE'})['revisions']), 1)

    def test_graph_cycle_is_explicit_curriculum_hold(self):
        self.call('revise-kitchen-skill', {'code':'S-TABLE','if_revision':1,'requires':'S-DUO'})
        result = self.call('skill-prerequisite-closure',{'code':'S-DUO'})
        self.assertEqual(result['status'],'hold_curriculum')
        self.assertTrue(result['problems'][0].startswith('cycle:'))

    def test_root_skill_requires_none(self):
        result = self.call('skill-prerequisite-closure', {'code': 'S-TABLE'})
        self.assertEqual(result['dependencies'], [])

    def test_successor_requires_root_skill(self):
        result = self.call('skill-prerequisite-closure', {'code': 'S-DUO'})
        self.assertEqual(result['dependencies'], ['S-TABLE'])
