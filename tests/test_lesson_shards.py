"""课次示教/盲测素材门禁：独立遍次、归边不变量、按词回查、1ms 读性能与晚到同遍合并。"""
import time

from domain import lesson_shards as ls
from domain.lesson_shards import ShardIndex
from runtime.storage import connect
from tests.setup_case import Scenario


class LessonShardTests(Scenario):
    def lesson(self, code='LS-T1', gloss='test word', dialect='north', **over):
        body = {
            'code': code, 'dialect': dialect, 'gloss': gloss, 'teacher': '北区老师',
            'teaching_camera': 'wide', 'blind_camera': 'normal',
        }
        body.update(over)
        return self.call('register-lesson', body)

    def shard(self, code, lesson, gloss, take, camera='normal', side=None, **over):
        body = {
            'code': code, 'lesson': lesson, 'dialect': 'north', 'gloss': gloss,
            'reel': 'REEL-' + take, 'take_id': take, 'camera': camera,
            'playable': 1, 'asset': code + '.mp4',
        }
        if side is not None:
            body['side'] = side
        body.update(over)
        return self.call('register-lesson-shard', body)

    def session_count(self, lesson):
        with connect(self.path) as conn:
            return conn.execute(
                'SELECT count(*) FROM lesson_sessions WHERE lesson=?', (lesson,)).fetchone()[0]

    # -- 种子里的完整故事样例 -------------------------------------------------

    def test_seed_story_reports_closeup_side_teaching_by_word(self):
        result = self.call('query-lesson-shards', {'gloss': 'library card'}, 'viewer')
        self.assertEqual(result['status'], 'queried')
        self.assertEqual(result['count'], 4)
        self.assertEqual(result['closeup_side'], 'teaching')
        self.assertEqual(result['camera_sides']['wide'], 'teaching')
        self.assertEqual(result['camera_sides']['normal'], 'blind')
        self.assertEqual(result['camera_sides']['closeup'], 'teaching')
        self.assertIn('TK-LW', result['sides']['teaching'])
        self.assertIn('TK-LN', result['sides']['blind'])

    def test_seed_rescue_lesson_closeup_kept_for_blind(self):
        result = self.call('query-lesson-shards', {'gloss': 'handshape difference'}, 'viewer')
        self.assertEqual(result['count'], 3)
        self.assertEqual(result['closeup_side'], 'blind')
        # 种子状态为开课前：普通机位与近景都在盲测侧；碰撞剔除逻辑由动态用例覆盖。
        self.assertEqual(set(result['sides']['blind']), {'TK-HC', 'TK-HN'})

    # -- 核心计数规则：片段数不等于遍次数 -------------------------------------

    def test_many_cuts_from_one_take_still_missing_a_side(self):
        self.lesson('LS-ONE', 'one-take word')
        for i in range(6):
            camera = 'wide' if i % 2 == 0 else 'normal'
            self.shard(f'OS-{i}', 'LS-ONE', 'one-take word', 'TK-ONLY',
                       camera=camera, side='teaching')
        result = self.call('start-lesson', {'code': 'LS-ONE'})
        self.assertEqual(result['status'], 'missing_blind_material')
        self.assertEqual(result['session_no'], 0)
        self.assertEqual(result['take_count'], 1)
        self.assertEqual(result['blind'], [])
        self.assertEqual(self.session_count('LS-ONE'), 0)

    def test_one_segment_per_side_independent_takes_opens(self):
        self.lesson('LS-OK', 'two-side word')
        self.shard('OK-W', 'LS-OK', 'two-side word', 'TK-W', camera='wide', side='teaching')
        self.shard('OK-N', 'LS-OK', 'two-side word', 'TK-N', camera='normal', side='blind')
        result = self.call('start-lesson', {'code': 'LS-OK'})
        self.assertEqual(result['status'], 'opened')
        self.assertTrue(result['created_session'])
        self.assertEqual(result['session_no'], 1)
        self.assertEqual(result['session_count'], 1)
        self.assertEqual(result['teaching_takes'], ['TK-W'])
        self.assertEqual(result['blind_takes'], ['TK-N'])
        self.assertEqual(self.session_count('LS-OK'), 1)

    def test_retry_start_reuses_the_single_session(self):
        self.lesson('LS-RETRY', 'retry word')
        self.shard('RT-W', 'LS-RETRY', 'retry word', 'TK-W', camera='wide', side='teaching')
        self.shard('RT-N', 'LS-RETRY', 'retry word', 'TK-N', camera='normal', side='blind')
        first = self.call('start-lesson', {'code': 'LS-RETRY'}, 'operator')
        second = self.call('start-lesson', {'code': 'LS-RETRY'}, 'operator')
        self.assertEqual(first['session_code'], second['session_code'])
        self.assertEqual(second['session_no'], 1)
        self.assertFalse(second['created_session'])
        self.assertEqual(self.session_count('LS-RETRY'), 1)
        lesson = self.call('get-lesson', {'code': 'LS-RETRY'}, 'admin')
        self.assertEqual(lesson['session_no'], 1)

    # -- 同一次动作的镜头归同一边 ---------------------------------------------

    def test_conflicting_sides_for_one_take_rejected(self):
        self.lesson('LS-CONF', 'conflict word')
        self.shard('CF-1', 'LS-CONF', 'conflict word', 'TK-X', camera='wide', side='teaching')
        self.rejected(
            'register-lesson-shard',
            {'code': 'CF-2', 'lesson': 'LS-CONF', 'gloss': 'conflict word',
             'take_id': 'TK-X', 'camera': 'normal', 'side': 'blind', 'asset': 'cf2.mp4'},
            'take_side_conflict')

    def test_assign_side_moves_every_shot_of_the_take(self):
        self.lesson('LS-ASG', 'assign word')
        self.shard('AS-1', 'LS-ASG', 'assign word', 'TK-AS', camera='normal')
        self.shard('AS-2', 'LS-ASG', 'assign word', 'TK-AS', camera='normal')
        result = self.call('assign-lesson-side',
                           {'lesson': 'LS-ASG', 'camera': 'normal', 'side': 'blind'}, 'operator')
        self.assertEqual(result['status'], 'assigned')
        self.assertEqual(result['take_ids'], ['TK-AS'])
        self.assertEqual(result['shards_updated'], 2)
        rows = self.call('browse-lesson-shard', {'lesson': 'LS-ASG', 'side': 'blind'}, 'admin')['items']
        self.assertEqual(sorted(r['code'] for r in rows), ['AS-1', 'AS-2'])

    # -- 近景归边可查 ---------------------------------------------------------

    def test_closeup_side_can_be_either_side_and_is_queryable(self):
        self.lesson('LS-CU', 'closeup word')
        self.shard('CU-W', 'LS-CU', 'closeup word', 'TK-W', camera='wide', side='teaching')
        self.shard('CU-N', 'LS-CU', 'closeup word', 'TK-N', camera='normal', side='blind')
        self.shard('CU-C', 'LS-CU', 'closeup word', 'TK-C', camera='closeup', side='blind')
        result = self.call('query-lesson-shards', {'gloss': 'closeup word'})
        self.assertEqual(result['count'], 3)
        self.assertEqual(result['closeup_side'], 'blind')
        self.assertEqual(result['close_up_side'], 'blind')
        self.assertEqual(result['closeup']['take_id'], 'TK-C')

    def test_chinese_camera_and_side_aliases_are_accepted(self):
        self.lesson('LS-CN', '中文手势词', dialect='北区')
        self.shard('CN-C', 'LS-CN', '中文手势词', 'TK-CN',
                    camera='手形近景', side='示教')
        result = self.call('query-lesson-shards', {'gloss': '中文手势词'}, 'viewer')
        self.assertEqual(result['count'], 1)
        self.assertEqual(result['closeup_side'], 'teaching')
        self.assertEqual(result['items'][0]['camera'], 'closeup')
        self.assertEqual(result['items'][0]['side'], 'teaching')

    # -- 晚到场记：同一遍碰撞后的状态机 ---------------------------------------

    def test_late_collision_after_open_marks_missing_without_new_session(self):
        self.lesson('LS-ARC', 'arc word')
        self.shard('AR-W1', 'LS-ARC', 'arc word', 'TK-W', camera='wide', side='teaching')
        self.shard('AR-W2', 'LS-ARC', 'arc word', 'TK-W', camera='wide', side='teaching')
        self.shard('AR-N', 'LS-ARC', 'arc word', 'TK-N', camera='normal', side='blind')
        self.shard('AR-C', 'LS-ARC', 'arc word', 'TK-C', camera='closeup', side='teaching')
        opened = self.call('start-lesson', {'code': 'LS-ARC'}, 'operator')
        self.assertEqual(opened['status'], 'opened')

        log = self.call('register-field-log', {
            'code': 'LOG-ARC', 'lesson': 'LS-ARC', 'kind': 'take_collision',
            'take_id': 'TK-N', 'same_as': 'TK-W',
            'note': '晚到场记：普通机位与全景是同一遍',
        }, 'operator')
        self.assertEqual(log['status'], 'missing_blind_material')
        self.assertEqual(log['log_code'], 'LOG-ARC')
        self.assertEqual(log['merge'], {'take_a': 'TK-N', 'take_b': 'TK-W',
                                        'log_code': 'LOG-ARC'})
        self.assertTrue(log['collisions'])
        self.assertEqual(log['blind'], [])

        retry = self.call('start-lesson', {'code': 'LS-ARC'}, 'operator')
        self.assertEqual(retry['status'], 'missing_blind_material')
        self.assertEqual(retry['session_no'], 1)
        self.assertEqual(self.session_count('LS-ARC'), 1)

        stored = self.call('get-lesson', {'code': 'LS-ARC'}, 'admin')
        self.assertEqual(stored['status'], 'missing_blind_material')

        recalled = self.call('query-lesson-shards', {'gloss': 'arc word'}, 'viewer')
        self.assertEqual(recalled['sides']['blind'], [])
        self.assertEqual(recalled['closeup_side'], 'teaching')
        # 已教过的全景遍次仍在示教侧（合并组保留在 teaching 列表）。
        self.assertIn('TK-W', recalled['sides']['teaching'])

    def test_closeup_reserved_for_blind_survives_collision(self):
        self.lesson('LS-RESCUE', 'rescue word')
        self.shard('RS-W', 'LS-RESCUE', 'rescue word', 'TK-W', camera='wide', side='teaching')
        self.shard('RS-N', 'LS-RESCUE', 'rescue word', 'TK-N', camera='normal', side='blind')
        self.shard('RS-C', 'LS-RESCUE', 'rescue word', 'TK-C', camera='closeup', side='blind')
        self.call('start-lesson', {'code': 'LS-RESCUE'}, 'operator')
        log = self.call('register-field-log', {
            'code': 'LOG-RS', 'lesson': 'LS-RESCUE',
            'take_id': 'TK-N', 'same_as': 'TK-W',
        }, 'operator')
        self.assertEqual(log['status'], 'opened')
        self.assertEqual([g['take_id'] for g in log['blind']], ['TK-C'])
        recalled = self.call('query-lesson-shards', {'gloss': 'rescue word'})
        self.assertEqual(recalled['sides']['blind'], ['TK-C'])
        self.assertEqual(recalled['closeup_side'], 'blind')

    def test_field_log_can_resolve_cameras_without_take_ids(self):
        self.lesson('LS-CAM', 'camera log word')
        self.shard('CM-W', 'LS-CAM', 'camera log word', 'TK-CW', camera='wide', side='teaching')
        self.shard('CM-N', 'LS-CAM', 'camera log word', 'TK-CN', camera='normal', side='blind')
        self.call('start-lesson', {'code': 'LS-CAM'}, 'operator')
        log = self.call('register-field-log', {
            'code': 'LOG-CAM', 'lesson': 'LS-CAM',
            'camera': '普通机位', 'same_as_camera': '全景',
        }, 'operator')
        self.assertEqual(log['merge']['take_a'], 'TK-CN')
        self.assertEqual(log['merge']['take_b'], 'TK-CW')
        self.assertEqual(log['status'], 'missing_blind_material')

    # -- 输入与权限 -----------------------------------------------------------

    def test_unknown_fields_rejected(self):
        self.rejected('register-lesson',
                      {'code': 'LS-BAD', 'dialect': 'north', 'gloss': 'w', 'star_meter': 1},
                      'unknown_fields')
        self.rejected('register-lesson-shard',
                      {'code': 'BS-1', 'lesson': 'LS-T1', 'gloss': 'w',
                       'take_id': 'T', 'camera': 'normal', 'bogus': True},
                      'unknown_fields')

    def test_dirty_code_rejected(self):
        self.rejected('register-lesson',
                      {'code': ' bad / internal ', 'dialect': 'north', 'gloss': 'w'},
                      'invalid_field')
        self.lesson('LS-DIRTY', 'dirty word')
        self.rejected('register-lesson-shard',
                      {'code': ' bad ', 'lesson': 'LS-DIRTY', 'gloss': 'dirty word',
                       'take_id': 'TK', 'camera': 'normal'},
                      'invalid_field')

    def test_duplicate_codes_keep_history(self):
        self.lesson('LS-DUP', 'dup word')
        self.rejected('register-lesson',
                      {'code': 'LS-DUP', 'dialect': 'north', 'gloss': 'dup word'},
                      'duplicate_code')
        self.shard('DP-1', 'LS-DUP', 'dup word', 'TK-DP', camera='wide', side='teaching')
        self.rejected('register-lesson-shard',
                      {'code': 'DP-1', 'lesson': 'LS-DUP', 'gloss': 'dup word',
                       'take_id': 'TK-DP', 'camera': 'wide'},
                      'duplicate_code')
        history = self.call('revisions-lesson', {'code': 'LS-DUP'}, 'admin')['revisions']
        self.assertEqual([r['action'] for r in history], ['registered'])

    def test_viewer_permissions(self):
        self.rejected('register-lesson',
                      {'code': 'LS-V', 'dialect': 'north', 'gloss': 'v word'},
                      'forbidden', 'viewer')
        self.rejected('register-lesson-shard',
                      {'code': 'V-1', 'lesson': 'LS-T1', 'gloss': 'test word',
                       'take_id': 'TK-V', 'camera': 'normal'},
                      'forbidden', 'viewer')
        self.rejected('start-lesson', {'code': 'LS-N-LIB'}, 'forbidden', 'viewer')
        self.rejected('register-field-log',
                      {'code': 'LOG-V', 'lesson': 'LS-N-LIB', 'take_id': 'a', 'same_as': 'b'},
                      'forbidden', 'viewer')
        # 按词回查对所有角色开放。
        shown = self.call('query-lesson-shards', {'gloss': 'library card'}, 'viewer')
        self.assertEqual(shown['status'], 'queried')

    def test_shard_revision_history_and_withdrawal(self):
        self.lesson('LS-RV', 'rev word')
        self.shard('RV-1', 'LS-RV', 'rev word', 'TK-RV', camera='wide', side='teaching')
        revised = self.call('revise-lesson-shard',
                            {'code': 'RV-1', 'if_revision': 1, 'gloss': 'rev word changed'},
                            'operator')
        self.assertEqual(revised['revision'], 2)
        history = self.call('revisions-lesson-shard', {'code': 'RV-1'}, 'admin')['revisions']
        self.assertEqual([r['action'] for r in history], ['revised', 'registered'])
        self.call('withdraw-lesson-shard', {'code': 'RV-1', 'if_revision': 2}, 'admin')
        items = self.call('browse-lesson-shard', {'lesson': 'LS-RV'}, 'admin')['items']
        self.assertEqual(items, [])
        self.rejected('revise-lesson-shard',
                      {'code': 'RV-1', 'if_revision': 3, 'gloss': 'x'},
                      'withdrawn_reference', 'operator')

    # -- 性能：128 段已评素材，连续 60 次查询至少 57 次在 1ms 内 --------------

    def test_word_index_128_shards_60_queries_under_one_ms(self):
        word = 'perf word 0139'
        records = [{'code': f'PERF-{i:03d}', 'gloss': word, 'take_id': f'TK-{i % 16}',
                    'camera': ('wide' if i % 3 == 0 else 'normal' if i % 3 == 1 else 'closeup'),
                    'side': ('teaching' if i % 2 == 0 else 'blind')}
                   for i in range(128)]
        index = ShardIndex(records)
        # 预热后连续查 60 次，复刻验收口径。
        index.query(word)
        fast = 0
        samples = []
        for _ in range(60):
            started = time.perf_counter()
            found = index.query(word)
            elapsed_ms = (time.perf_counter() - started) * 1000
            samples.append(elapsed_ms)
            if elapsed_ms < 1.0:
                fast += 1
        self.assertEqual(found['count'], 128)
        self.assertGreaterEqual(fast, 57, msg=f'slow samples ms: {sorted(samples)[-5:]}')

    def test_command_query_over_128_persisted_shards_meets_sla(self):
        word = 'persisted perf word'
        with connect(self.path) as conn:
            ls.register_lesson(conn, {'code': 'LS-PERF', 'dialect': 'north', 'gloss': word}, 'admin')
            for i in range(128):
                ls.register_shard(conn, {
                    'code': f'PF-{i:03d}', 'lesson': 'LS-PERF', 'gloss': word,
                    'reel': f'REEL-{i % 8}', 'take_id': f'TKPF-{i % 16}',
                    'camera': ('wide' if i % 3 == 0 else 'normal' if i % 3 == 1 else 'closeup'),
                    'side': ('teaching' if i % 2 == 0 else 'blind'),
                    'playable': 1, 'asset': f'pf-{i}.mp4',
                }, 'admin')
        # 经过完整调度器的一次按词回查拿到全部 128 段。
        result = self.call('query-lesson-shards', {'gloss': word})
        self.assertEqual(result['count'], 128)

        # 直接在复用连接上连续回查，验证领域读路径本身的毫秒预算。
        with connect(self.path) as conn:
            fast = 0
            worst = []
            for _ in range(60):
                started = time.perf_counter()
                ls.query_shards(conn, {'gloss': word}, 'admin')
                elapsed_ms = (time.perf_counter() - started) * 1000
                worst.append(elapsed_ms)
                if elapsed_ms < 1.0:
                    fast += 1
            self.assertGreaterEqual(fast, 57,
                                    msg=f'worst ms: {sorted(worst)[-5:]}')

    def test_index_alias_entry_points_share_bucket_behavior(self):
        from domain.lesson_materials import LessonMaterialIndex
        index = LessonMaterialIndex([{'code': 'X1', 'gloss': 'alias word'}])
        self.assertEqual(index.lookup('alias word')['count'], 1)
        self.assertEqual(index.by_gloss('alias word')['items'][0]['code'], 'X1')
        self.assertEqual(ls.gloss_key('  Hello　World '), ls.gloss_key('hello world'))
