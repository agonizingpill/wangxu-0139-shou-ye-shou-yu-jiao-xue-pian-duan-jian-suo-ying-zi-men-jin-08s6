"""词库影子发布阀的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class CandidateGatesTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-release-gate', {'code': 'G-SIGN', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-release-gate', {'code': 'G-SIGN'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'G-SIGN', 'revision_tag': 'october-calibrated', 'oldest_sample': 950, 'minimum_each': 1, 'max_drop': 0.08, 'preferred': 'candidate', 'release_group': '课堂值班组'}
        payload['code'] = ' bad / internal '
        self.rejected('register-release-gate', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-release-gate')['items']), 1)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-release-gate', {'code': 'G-SIGN', 'revision_tag': 'october-calibrated', 'oldest_sample': 950, 'minimum_each': 1, 'max_drop': 0.08, 'preferred': 'candidate', 'release_group': '课堂值班组'}, 'duplicate_code')
        history = self.call('revisions-release-gate', {'code': 'G-SIGN'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'G-SIGN')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-release-gate', {'code': 'G-SIGN', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-release-gate', {'code': 'G-SIGN'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-release-gate', {'code': 'G-SIGN', 'if_revision': 1})
        self.assertNotIn('G-SIGN', [row['code'] for row in self.call('browse-release-gate')['items']])
        changes = self.call('revisions-release-gate', {'code': 'G-SIGN'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-release-gate', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-release-gate', {'revision_tag': 'october-calibrated'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'G-SIGN' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-release-gate', {'code': 'G-SIGN', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-release-gate', {'code': 'G-SIGN'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-release-gate', {'code': 'G-SIGN', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-release-gate', {'code': 'G-SIGN'})['revisions']), 1)

    def test_revoked_clip_does_not_leak_in_baseline_fallback(self):
        self.call('revise-gloss-clip',{'code':'CL-N','if_revision':1,'allowed':0})
        lookup = self.call('resolve-live-gloss',{'code':'G-SIGN','query':'Q-N'})
        self.assertEqual(lookup['status'],'baseline')
        self.assertEqual(lookup['clips'],[])
        self.assertIn('hidden_candidate',lookup['warnings'])

    def test_missing_geography_stops_release_of_other_region(self):
        self.call('withdraw-shadow-request',{'code':'RANK-S','if_revision':1})
        lookup = self.call('resolve-live-gloss',{'code':'G-SIGN','query':'Q-N'})
        self.assertEqual(lookup['status'],'baseline')
        self.assertIn('coverage_south',lookup['warnings'])

    def test_balanced_shadow_activates_new_rank(self):
        result = self.call('resolve-live-gloss', {'code': 'G-SIGN', 'query': 'Q-N'})
        self.assertEqual(result['status'], 'candidate')
        self.assertEqual(result['warnings'], [])
