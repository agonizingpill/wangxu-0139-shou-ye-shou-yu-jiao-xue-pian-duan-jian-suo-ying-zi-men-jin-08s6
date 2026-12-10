"""已复核教学标注的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class GlossJudgmentsTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-gloss-label', {'code': 'LAB-N', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-gloss-label', {'code': 'LAB-N'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'LAB-N', 'query': 'Q-N', 'clip': 'CL-N', 'grade': 3, 'clip_seen': 1, 'query_seen': 1, 'annotator': '北组双评合议'}
        payload['code'] = ' bad / internal '
        self.rejected('register-gloss-label', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-gloss-label')['items']), 2)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-gloss-label', {'code': 'LAB-N', 'query': 'Q-N', 'clip': 'CL-N', 'grade': 3, 'clip_seen': 1, 'query_seen': 1, 'annotator': '北组双评合议'}, 'duplicate_code')
        history = self.call('revisions-gloss-label', {'code': 'LAB-N'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'LAB-N')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-gloss-label', {'code': 'LAB-N', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-gloss-label', {'code': 'LAB-N'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-gloss-label', {'code': 'LAB-N', 'if_revision': 1})
        self.assertNotIn('LAB-N', [row['code'] for row in self.call('browse-gloss-label')['items']])
        changes = self.call('revisions-gloss-label', {'code': 'LAB-N'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-gloss-label', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-gloss-label', {'query': 'Q-N'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'LAB-N' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-gloss-label', {'code': 'LAB-N', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-gloss-label', {'code': 'LAB-N'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-gloss-label', {'code': 'LAB-N', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-gloss-label', {'code': 'LAB-N'})['revisions']), 1)

    def test_ready_labels_with_verified_region(self):
        result = self.call('ready-dialect-labels', {'query': 'Q-N'})
        self.assertEqual(result['status'], 'labels_ready')
        self.assertEqual(result['labels'], {'CL-N': 3})
