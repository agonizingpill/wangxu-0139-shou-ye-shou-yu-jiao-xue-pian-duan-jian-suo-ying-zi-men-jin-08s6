"""方言标注查询的持久状态、脏输入及在线操作。"""
from tests.setup_case import Scenario


class GlossQueriesTests(Scenario):
    def test_seed_does_not_replace_live_revision(self):
        from app import seed
        self.call('withdraw-gloss-query', {'code': 'Q-N', 'if_revision': 1})
        seed(self.path)
        record = self.call('get-gloss-query', {'code': 'Q-N'})
        self.assertEqual((record['revision'], record['withdrawn']), (2, 1))

    def test_dirty_key_rejected(self):
        payload = {'code': 'Q-N', 'dialect': 'north', 'utterance': 'library card', 'normalize_mode': 'nfc', 'instruction': '教学词不含句子语法', 'sample_count': 1, 'release_channel': 'lesson-v1'}
        payload['code'] = ' bad / internal '
        self.rejected('register-gloss-query', payload, 'invalid_field')
        self.assertEqual(len(self.call('browse-gloss-query')['items']), 2)

    def test_duplicate_code_keeps_original_history(self):
        self.rejected('register-gloss-query', {'code': 'Q-N', 'dialect': 'north', 'utterance': 'library card', 'normalize_mode': 'nfc', 'instruction': '教学词不含句子语法', 'sample_count': 1, 'release_channel': 'lesson-v1'}, 'duplicate_code')
        history = self.call('revisions-gloss-query', {'code': 'Q-N'})['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])
        self.assertEqual(history[0]['snapshot']['code'], 'Q-N')

    def test_old_writer_cannot_replace_current_state(self):
        self.rejected('revise-gloss-query', {'code': 'Q-N', 'if_revision': 2}, 'stale_revision')
        self.assertEqual(self.call('get-gloss-query', {'code': 'Q-N'})['revision'], 1)

    def test_withdrawal_changes_online_list_but_preserves_history(self):
        self.call('withdraw-gloss-query', {'code': 'Q-N', 'if_revision': 1})
        self.assertNotIn('Q-N', [row['code'] for row in self.call('browse-gloss-query')['items']])
        changes = self.call('revisions-gloss-query', {'code': 'Q-N'})['revisions']
        self.assertEqual([(r['revision'], r['snapshot']['withdrawn']) for r in changes], [(2, 1), (1, 0)])

    def test_unknown_filter_is_not_silently_ignored(self):
        self.rejected('browse-gloss-query', {'star_meter': 1}, 'unknown_fields')
        results = self.call('browse-gloss-query', {'dialect': 'north'}, 'viewer')['items']
        self.assertTrue(any(row['code'] == 'Q-N' for row in results))

    def test_reviewer_permissions(self):
        self.rejected('withdraw-gloss-query', {'code': 'Q-N', 'if_revision': 1}, 'forbidden', 'viewer')
        self.assertEqual(self.call('get-gloss-query', {'code': 'Q-N'}, 'viewer')['withdrawn'], 0)

    def test_noop_does_not_advance_revision(self):
        record = self.call('revise-gloss-query', {'code': 'Q-N', 'if_revision': 1})
        self.assertEqual(record['revision'], 1)
        self.assertEqual(len(self.call('revisions-gloss-query', {'code': 'Q-N'})['revisions']), 1)

    def test_classroom_gloss_normalized(self):
        result = self.call('gloss-query-terms', {'code': 'Q-N', 'utterance': 'LiBrÁry   Card'})
        self.assertEqual(result['terms'], ['card', 'library'])

    def test_punctuation_does_not_sample_query(self):
        result = self.call('gloss-query-terms', {'code': 'Q-N', 'utterance': ':::--'})
        self.assertEqual(result['status'], 'manual_gloss')
