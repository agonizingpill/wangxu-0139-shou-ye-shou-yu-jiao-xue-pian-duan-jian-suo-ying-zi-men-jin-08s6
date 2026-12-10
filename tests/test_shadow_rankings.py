"""候选排序影子样本的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class ShadowRankingsTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-shadow-request', {'code': 'RANK-N', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-shadow-request', {'code': 'RANK-N'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'RANK-N', 'query': 'Q-N', 'revision_tag': 'october-calibrated', 'candidate': 'CL-N', 'baseline': 'CL-N', 'arrival': 970, 'query_seen': 1}
        payload['code'] = ' bad / internal '
        self.rejected('register-shadow-request', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-shadow-request')['items']), 2)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-shadow-request', {'code': 'RANK-N', 'query': 'Q-N', 'revision_tag': 'october-calibrated', 'candidate': 'CL-N', 'baseline': 'CL-N', 'arrival': 970, 'query_seen': 1}, 'duplicate_code')
        history = self.call('revisions-shadow-request', {'code': 'RANK-N'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'RANK-N')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-shadow-request', {'code': 'RANK-N', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-shadow-request', {'code': 'RANK-N'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-shadow-request', {'code': 'RANK-N', 'if_revision': 1})
        self.assertNotIn('RANK-N', [row['code'] for row in self.call('browse-shadow-request')['items']])
        changes = self.call('revisions-shadow-request', {'code': 'RANK-N'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-shadow-request', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-shadow-request', {'query': 'Q-N'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'RANK-N' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-shadow-request', {'code': 'RANK-N', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-shadow-request', {'code': 'RANK-N'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-shadow-request', {'code': 'RANK-N', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-shadow-request', {'code': 'RANK-N'})['revisions']), 1)

    def test_repeated_candidate_ids_are_not_extra_relevance(self):
        self.call('revise-shadow-request',{'code':'RANK-N','if_revision':1,'candidate':'CL-N CL-N'})
        result = self.call('compare-shadow-query',{'code':'RANK-N'})
        self.assertEqual(result['status'],'duplicates')
        self.assertIsNone(result['delta'])

    def test_paired_rank_comparison(self):
        result = self.call('compare-shadow-query', {'code': 'RANK-N'})
        self.assertEqual(result['status'], 'measured')
        self.assertEqual(result['delta'], 0.0)
