"""手语教学片段的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class TeachingClipsTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-gloss-clip', {'code': 'CL-N', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-gloss-clip', {'code': 'CL-N'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'CL-N', 'dialect': 'north', 'gloss': 'library card', 'start_ms': 12600, 'stop_ms': 16700, 'allowed': 1, 'asset': 'hall-north-short.mp4', 'edition': 3}
        payload['code'] = ' bad / internal '
        self.rejected('register-gloss-clip', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-gloss-clip')['items']), 2)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-gloss-clip', {'code': 'CL-N', 'dialect': 'north', 'gloss': 'library card', 'start_ms': 12600, 'stop_ms': 16700, 'allowed': 1, 'asset': 'hall-north-short.mp4', 'edition': 3}, 'duplicate_code')
        history = self.call('revisions-gloss-clip', {'code': 'CL-N'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'CL-N')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-gloss-clip', {'code': 'CL-N', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-gloss-clip', {'code': 'CL-N'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-gloss-clip', {'code': 'CL-N', 'if_revision': 1})
        self.assertNotIn('CL-N', [row['code'] for row in self.call('browse-gloss-clip')['items']])
        changes = self.call('revisions-gloss-clip', {'code': 'CL-N'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-gloss-clip', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-gloss-clip', {'dialect': 'north'}, 'admin')['items']
        self.assertTrue(any(row['code'] == 'CL-N' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-gloss-clip', {'code': 'CL-N', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-gloss-clip', {'code': 'CL-N'}, 'admin')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-gloss-clip', {'code': 'CL-N', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-gloss-clip', {'code': 'CL-N'})['revisions']), 1)

    def test_authorized_temporal_span(self):
        result = self.call('clip-location', {'code': 'CL-N', 'dialect': 'north'})
        self.assertEqual(result['span'], [12600, 16700])

    def test_dialect_limit_not_hidden_behind_title(self):
        result = self.call('clip-location', {'code': 'CL-N', 'dialect': 'south'})
        self.assertEqual(result['status'], 'hidden')

    def test_non_admin_cannot_read_raw_asset_after_consent_revocation(self):
        self.call('revise-gloss-clip', {'code':'CL-N','if_revision':1,'allowed':0}, 'operator')
        self.rejected('get-gloss-clip', {'code':'CL-N'}, 'forbidden', 'viewer')
        self.rejected('browse-gloss-clip', {}, 'forbidden', 'viewer')
        shown = self.call('clip-location', {'code':'CL-N','dialect':'north'}, 'viewer')
        self.assertEqual(shown, {'status':'hidden','asset':None})
