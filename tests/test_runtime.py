import json
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from agent_core import DirectorRuntime, ProjectStore
from agent_core.asset_registry import AssetRegistry
from agent_core.renderers import build_prompt, render_prompt
from tests.support import prepared, plan, mapping, manifest, understanding, SCRIPT, snapshot


class TestRuntime(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = ProjectStore(self.tmp.name)

    def ready(self, **kwargs):
        return prepared(self.store, **kwargs)

    def qc_ready(self, **kwargs):
        runtime = self.ready(**kwargs)
        runtime.submit_plan(plan(mapping(kwargs.get('duration', 12), kwargs.get('count', 1))[0]))
        self.assertTrue(runtime.run_qc()['passed'])
        return runtime

    def test_unapproved_cannot_generate_or_advance(self):
        r = self.ready()
        r.submit_plan(plan())
        for method in [r.generate_prompt, r.next_segment, r.director_plan, r.final_prompt]:
            with self.assertRaises(ValueError): method()
        r.run_qc()
        with self.assertRaises(ValueError): r.generate_prompt()

    def test_full_single_segment_workflow(self):
        r = self.qc_ready(profile=15)
        self.assertIn('表情变化', r.director_plan())
        r.approve('确认', 1)
        output = r.generate_prompt()
        for heading in ['任务', '资产与空间', '表演', '时间轴', 'Animation Timing', '声音', '连续性与限制']:
            self.assertIn(heading, output)
        for ban in ['BGM=FORBIDDEN', '禁止 BGM', '禁止配乐', '禁止背景音乐']:
            self.assertIn(ban, output)
        self.assertNotIn('为什么这样拍', output)
        self.assertNotIn('导演理由', output)
        self.assertLessEqual(len(output), 4200)
        self.assertEqual(r.final_prompt(), output)
        self.assertEqual(r.status()['state'], 'SEGMENT_COMPLETE')
        r.next_segment()
        self.assertEqual(r.status()['state'], 'PROJECT_COMPLETE')

    def test_confirmation_exact_and_no_implicit_yes(self):
        r = self.qc_ready()
        for text in ['不可以', '我还没确认', '确认，但修改一下', '可以加一个镜头吗', '', '继续']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                r.approve(text, 1)
        self.assertEqual(r.status()['state'], 'WAIT_USER_APPROVAL')

    def test_supported_confirmation_phrases(self):
        for i, text in enumerate(['确认', '可以', '就这样拍', '继续生成提示词']):
            r = self.qc_ready(project_id=f'approval{i}')
            r.approve(text, 1)
            self.assertEqual(r.status()['state'], 'GENERATE_SEEDANCE_PROMPT')

    def test_stale_revision_rejected(self):
        r = self.qc_ready()
        with self.assertRaises(ValueError): r.approve('确认', 0)

    def test_revision_clears_approval_and_reruns_qc(self):
        r = self.qc_ready()
        r.approve('确认', 1)
        revised = plan()
        revised['timing'].append('延长眼神停顿，动作仍在 12 秒内完成。')
        r.submit_plan(revised, '眼神多停一下')
        doc = self.store.load('demo')
        self.assertEqual(doc['state']['state'], 'DIRECTOR_PLAN')
        self.assertEqual(doc['state']['approved_segments'], [])
        self.assertIsNone(doc['segments'][0]['approval'])
        self.assertIsNone(doc['segments'][0]['qc_report'])
        with self.assertRaises(ValueError): r.generate_prompt()
        r.run_qc()
        with self.assertRaises(ValueError): r.approve('确认', 1)
        r.approve('确认', 2)
        r.generate_prompt()

    def test_qc_failure_does_not_reach_user(self):
        r = self.ready()
        p = plan()
        p['qc_review']['checks']['A01']['passed'] = False
        r.submit_plan(p)
        self.assertFalse(r.run_qc()['passed'])
        self.assertEqual(r.status()['state'], 'DIRECTOR_PLAN')
        with self.assertRaises(ValueError): r.director_plan()
        with self.assertRaises(ValueError): r.approve('确认', 1)

    def test_qc_missing_check_fails(self):
        r = self.ready()
        p = plan()
        del p['qc_review']['checks']['B01']
        r.submit_plan(p)
        self.assertFalse(r.run_qc()['passed'])

    def test_cannot_self_declare_qc(self):
        r = self.ready()
        p = plan(); p['qc_passed'] = True
        with self.assertRaises(ValueError): r.submit_plan(p)

    def test_empty_motive_rejected(self):
        r = self.ready(); p = plan(); p['shots'][0]['motivation'] = ''
        with self.assertRaises(ValueError): r.submit_plan(p)

    def test_random_camera_motive_rejected(self):
        r = self.ready(); p = plan(); p['shots'][0]['motivation'] = '为了丰富镜头'
        with self.assertRaises(ValueError): r.submit_plan(p)

    def test_audio_bgm_rejected(self):
        r = self.ready(); p = plan(); p['audio']['bgm'] = 'OPTIONAL'
        with self.assertRaises(ValueError): r.submit_plan(p)

    def test_profile_15_rejects_16(self):
        r = DirectorRuntime.create(self.store, 'demo', 15)
        r.load_script(SCRIPT); r.record_understanding(understanding()); r.request_assets({'assets': []})
        r.close_asset_decision(); r.finish_asset_review()
        m = mapping(16); m[0]['required_assets'] = []
        with self.assertRaises(ValueError): r.map_segments(m)

    def test_profile_30_rejects_31(self):
        r = DirectorRuntime.create(self.store, 'demo', 30)
        r.load_script(SCRIPT); r.record_understanding(understanding()); r.request_assets({'assets': []})
        r.close_asset_decision(); r.finish_asset_review()
        m = mapping(31); m[0]['required_assets'] = []
        with self.assertRaises(ValueError): r.map_segments(m)

    def test_profile_boundaries_generate(self):
        for limit in [15, 30]:
            r = self.qc_ready(project_id=f'limit{limit}', profile=limit, duration=limit)
            r.approve('确认', 1); r.generate_prompt()

    def test_cannot_inject_oversized_prompt(self):
        r = self.qc_ready(profile=15); r.approve('确认', 1)
        doc = self.store.load('demo'); segment = doc['segments'][0]
        prompt = build_prompt(segment, AssetRegistry(doc['assets']), 15)
        prompt['duration_sec'] = 16
        with self.assertRaises(ValueError): render_prompt(prompt, 15, segment=segment)

    def test_renderer_requires_approval_context(self):
        with self.assertRaises(ValueError): render_prompt({}, 30)

    def test_renderer_rejects_missing_bgm_marker(self):
        r = self.qc_ready(); r.approve('确认', 1)
        from agent_core.resources import read_text
        template = read_text('prompts/seedance_submission_template.md').replace('- BGM=FORBIDDEN\n', '')
        with patch('agent_core.renderers.read_text', return_value=template):
            with self.assertRaises(ValueError): r.generate_prompt()
        self.assertEqual(r.status()['state'], 'GENERATE_SEEDANCE_PROMPT')

    def test_next_segment_has_no_approval_or_final_prompt(self):
        r = self.qc_ready(count=2); r.approve('确认', 1); r.generate_prompt(); r.next_segment()
        doc = self.store.load('demo'); next_s = doc['segments'][1]
        self.assertIsNone(next_s['director_plan']); self.assertIsNone(next_s['approval']); self.assertIsNone(next_s['final_prompt'])
        self.assertFalse(next_s['asset_gate_passed'])
        self.assertEqual(r.check_segment_assets(), [])
        self.assertFalse(AssetRegistry(doc['assets']).should_reask('hero'))
        with self.assertRaises(ValueError): r.generate_prompt()

    def test_next_segment_rejects_wrong_stance(self):
        r = self.qc_ready(count=2); r.approve('确认', 1); r.generate_prompt(); r.next_segment(); r.check_segment_assets()
        wrong = snapshot(); wrong['characters']['小林']['position'] = '码头右侧'
        with self.assertRaises(ValueError): r.submit_plan(plan(mapping(count=2)[1], wrong))

    def test_documented_movement_carries_to_next(self):
        r = self.ready(count=2); p = plan()
        p['continuity']['end']['characters']['小林']['position'] = '码头左侧后退一步'
        p['continuity']['changes'] = [{'path': 'characters.小林.position', 'before': '码头左侧', 'after': '码头左侧后退一步', 'at_sec': 9, 'shot_id': 'C2', 'reason': '受到异响惊吓后退一步，镜头内可见。'}]
        p['shots'][1]['action'] += '小林后退一步。'
        r.submit_plan(p); r.run_qc(); r.approve('确认', 1); r.generate_prompt(); r.next_segment(); r.check_segment_assets()
        r.submit_plan(plan(mapping(count=2)[1], p['continuity']['end']))
        r.run_qc(); r.approve('可以', 1); r.generate_prompt(); r.next_segment()
        self.assertEqual(r.status()['state'], 'PROJECT_COMPLETE')

    def test_undocumented_position_change_rejected(self):
        r = self.ready(); p = plan(); p['continuity']['end']['characters']['小林']['position'] = '右侧'
        with self.assertRaises(ValueError): r.submit_plan(p)

    def test_undocumented_costume_change_rejected(self):
        r = self.ready(); p = plan(); p['continuity']['end']['characters']['小林']['costume'] = '蓝衣'
        with self.assertRaises(ValueError): r.submit_plan(p)

    def test_wrong_change_shot_rejected(self):
        r = self.ready(); p = plan()
        p['continuity']['changes'] = [{'path': 'characters.小林.position', 'before': '码头左侧', 'after': '右侧', 'at_sec': 9, 'shot_id': 'C1', 'reason': '后退'}]
        with self.assertRaises(ValueError): r.submit_plan(p)

    def test_optional_unknown_not_model_generated(self):
        r = self.qc_ready(optional=True); r.approve('确认', 1); r.generate_prompt()
        prompt = self.store.load('demo')['segments'][0]['final_prompt']
        self.assertFalse(any('decoration' in item for item in prompt['model_generated_items']))

    def test_no_bulk_future_plan(self):
        r = self.ready(count=2)
        with self.assertRaises(ValueError): r.submit_plan(plan(mapping(count=2)[1]))

    def test_pending_questions_block_approval(self):
        r = self.ready(); p = plan(); p['user_decisions'] = ['小林是否拿手电？']
        r.submit_plan(p); r.run_qc()
        with self.assertRaises(ValueError): r.approve('确认', 1)

    def test_script_and_asset_gate_cannot_be_skipped(self):
        r = DirectorRuntime.create(self.store, 'demo')
        for method in [lambda: r.map_segments(mapping()), lambda: r.submit_plan(plan()), r.generate_prompt]:
            with self.assertRaises(ValueError): method()

    def test_empty_script_rejected(self):
        r = DirectorRuntime.create(self.store, 'demo')
        with self.assertRaises(ValueError): r.load_script(' ')

    def test_missing_requires_user_explicit_statement(self):
        r = DirectorRuntime.create(self.store, 'demo'); r.load_script(SCRIPT); r.record_understanding(understanding()); r.request_assets(manifest())
        for text in ['不知道有没有', '还没找到', '没有吗？']:
            with self.assertRaises(ValueError): r.confirm_missing('hero', text, ['角色'])

    def test_unknown_segment_asset_blocks(self):
        r = DirectorRuntime.create(self.store, 'demo'); r.load_script(SCRIPT); r.record_understanding(understanding()); r.request_assets(manifest())
        r.close_asset_decision(); r.finish_asset_review(); r.map_segments(mapping())
        self.assertEqual(set(r.check_segment_assets()), {'hero', 'dock'})
        self.assertEqual(r.status()['state'], 'CHECK_SEGMENT_ASSETS')
        r.confirm_missing('hero', '没有', ['主角，码头左侧，正常人类尺度，夸张商业动画。'])
        self.assertEqual(r.check_segment_assets(), ['dock'])

    def test_unreviewed_image_blocks(self):
        r = DirectorRuntime.create(self.store, 'demo'); r.load_script(SCRIPT); r.record_understanding(understanding()); r.request_assets(manifest())
        path = str(Path(self.tmp.name) / 'hero.png'); Image.new('RGB', (8, 8), 'yellow').save(path)
        r.register_image('hero', [path]); r.close_asset_decision()
        with self.assertRaises(ValueError): r.finish_asset_review()
        stored_paths = AssetRegistry(self.store.load('demo')['assets']).assets['hero'].image_paths
        review = {'visual_identity': ['黄色轮廓：合成色块测试图'], 'spatial_clues': [], 'performance_clues': [], 'continuity_anchors': ['黄色'], 'uncertainties': ['测试色块不能判断人物'], 'reviewer': '测试', 'inspected_paths': stored_paths}
        r.review_image('hero', review); r.finish_asset_review()
        self.assertEqual(r.status()['state'], 'SEGMENT_SCRIPT')

    def test_no_visual_review_for_missing_asset(self):
        r = self.ready()
        with self.assertRaises(ValueError): r.review_image('hero', {})

    def test_restart_retains_approval_and_missing_decisions(self):
        r = self.qc_ready(); r.approve('确认', 1)
        resumed = DirectorRuntime(ProjectStore(self.tmp.name), 'demo')
        self.assertEqual(resumed.status()['state'], 'GENERATE_SEEDANCE_PROMPT')
        self.assertFalse(AssetRegistry(self.store.load('demo')['assets']).should_reask('hero'))
        resumed.generate_prompt()

    def test_failed_operation_atomic(self):
        r = self.ready(); before = self.store.load('demo')
        with self.assertRaises(ValueError): r.generate_prompt()
        self.assertEqual(self.store.load('demo'), before)

    def test_model_generated_items_never_faked_as_refs(self):
        r = self.qc_ready(); r.approve('确认', 1); r.generate_prompt()
        prompt = self.store.load('demo')['segments'][0]['final_prompt']
        self.assertEqual(prompt['assets'], [])
        self.assertEqual(len(prompt['model_generated_items']), 2)

    def test_missing_actor_performance_rejected(self):
        r = self.ready(); p = plan(); p['continuity']['start']['characters']['同伴'] = {'position': '左后方'}; p['continuity']['end']['characters']['同伴'] = {'position': '左后方'}
        with self.assertRaises(ValueError): r.submit_plan(p)

    def test_qc_self_correction_without_invented_user_request(self):
        r = self.ready(); p = plan(); p['qc_review']['checks']['E01']['passed'] = False
        r.submit_plan(p); r.run_qc()
        r.submit_plan(plan())
        self.assertTrue(r.run_qc()['passed'])
        event = [h for h in self.store.load('demo')['history'] if h['action'] == 'submit_plan'][-1]
        self.assertIsNone(event['user_modification']); self.assertIn('自我修正', event['revision_reason'])

    def test_positive_music_request_in_action_rejected(self):
        r = self.ready(); p = plan(); p['shots'][0]['action'] += '加入紧张音乐。'
        with self.assertRaises(ValueError): r.submit_plan(p)

    def test_dialogue_requires_character_label(self):
        r = self.ready(); p = plan(); p['audio']['dialogue'] = ['是谁？']
        with self.assertRaises(ValueError): r.submit_plan(p)
        p['audio']['dialogue'] = ['小林：是谁？']; r.submit_plan(p)

    def test_map_rejects_missing_script_ending(self):
        r = DirectorRuntime.create(self.store, 'demo'); r.load_script(SCRIPT); r.record_understanding(understanding()); r.request_assets({'assets': []}); r.close_asset_decision(); r.finish_asset_review()
        m = mapping(); m[0]['required_assets'] = []; m[0]['end_content'] = m[0]['start_content']
        with self.assertRaises(ValueError): r.map_segments(m)

    def test_map_rejects_script_reordering(self):
        r = DirectorRuntime.create(self.store, 'demo'); r.load_script(SCRIPT); r.record_understanding(understanding()); r.request_assets({'assets': []}); r.close_asset_decision(); r.finish_asset_review()
        m = mapping(count=2)[::-1]
        for s in m: s['required_assets'] = []
        with self.assertRaises(ValueError): r.map_segments(m)

    def test_map_rejects_detailed_future_design(self):
        r = DirectorRuntime.create(self.store, 'demo'); r.load_script(SCRIPT); r.record_understanding(understanding()); r.request_assets({'assets': []}); r.close_asset_decision(); r.finish_asset_review()
        m = mapping(); m[0]['required_assets'] = []; m[0]['shots'] = plan()['shots']
        with self.assertRaises(ValueError): r.map_segments(m)

    def test_bool_revision_is_not_revision_number(self):
        r = self.qc_ready()
        with self.assertRaises(ValueError): r.approve('确认', True)

    def test_explicit_script_scene_cut_can_reset_continuity(self):
        script = SCRIPT + '切到仓库内，小林站在门口。'
        r = DirectorRuntime.create(self.store, 'demo'); r.load_script(script); r.record_understanding(understanding()); r.request_assets(manifest())
        r.confirm_missing('hero', '没有', ['小林：黄色雨衣，正常人类尺度，商业动画。']); r.confirm_missing('dock', '没有', ['码头与仓库：按剧本位置生成，真实尺度，商业动画。'])
        r.close_asset_decision(); r.finish_asset_review()
        m = mapping(count=2); m[0]['end_content'] = '小林后退一步，稳住重心。'; m[1]['start_content'] = m[1]['end_content'] = '切到仓库内，小林站在门口。'
        r.map_segments(m); r.check_segment_assets(); r.submit_plan(plan(m[0])); r.run_qc(); r.approve('确认', 1); r.generate_prompt(); r.next_segment(); r.check_segment_assets()
        p = plan(m[1]); p['continuity']['start']['characters']['小林']['position'] = '仓库门口'; p['continuity']['start']['scene']['box'] = '仓库右侧'
        p['continuity']['end'] = deepcopy(p['continuity']['start'])
        p['continuity']['entry_changes'] = [{'path': 'characters.小林.position', 'before': '码头左侧', 'after': '仓库门口', 'source': 'SCENE_CUT', 'script_excerpt': m[1]['start_content'], 'reason': '原剧本明确切到仓库'}, {'path': 'scene.box', 'before': '右后方', 'after': '仓库右侧', 'source': 'SCENE_CUT', 'script_excerpt': m[1]['start_content'], 'reason': '新场景重新锁定背景位置，需视觉审核'}]
        r.submit_plan(p); self.assertTrue(r.run_qc()['passed']); r.approve('确认', 1); r.generate_prompt()

    def test_continuity_reset_with_invented_script_evidence_rejected(self):
        r = self.qc_ready(count=2); r.approve('确认', 1); r.generate_prompt(); r.next_segment(); r.check_segment_assets()
        p = plan(mapping(count=2)[1]); p['continuity']['start']['characters']['小林']['position'] = '右侧'; p['continuity']['end'] = deepcopy(p['continuity']['start'])
        p['continuity']['entry_changes'] = [{'path': 'characters.小林.position', 'before': '码头左侧', 'after': '右侧', 'source': 'SCENE_CUT', 'script_excerpt': '剧本里根本没有的场景切换', 'reason': '不能伪造'}]
        with self.assertRaises(ValueError): r.submit_plan(p)

    def test_available_assets_strictly_referenced_after_real_review(self):
        r = DirectorRuntime.create(self.store, 'demo'); r.load_script(SCRIPT); r.record_understanding(understanding()); r.request_assets(manifest())
        path = str(Path(self.tmp.name) / 'hero.png'); Image.new('RGB', (8, 8), 'yellow').save(path)
        r.register_image('hero', [path]); r.confirm_missing('dock', '没有', ['码头，护栏背景，正常尺度，商业动画。']); r.close_asset_decision()
        stored = AssetRegistry(self.store.load('demo')['assets']).assets['hero'].image_paths
        r.review_image('hero', {'visual_identity': ['黄色测试块'], 'spatial_clues': [], 'performance_clues': [], 'continuity_anchors': ['黄色'], 'uncertainties': ['测试用图片，无视觉人物语义'], 'reviewer': '测试', 'inspected_paths': stored})
        r.finish_asset_review(); r.map_segments(mapping()); r.check_segment_assets(); r.submit_plan(plan()); r.run_qc(); r.approve('确认', 1); r.generate_prompt()
        prompt = self.store.load('demo')['segments'][0]['final_prompt']
        self.assertTrue(any('@hero' in ref and stored[0] in ref for ref in prompt['assets']))
        self.assertFalse(any('hero' in item for item in prompt['model_generated_items']))

    def test_later_provided_asset_does_not_rewrite_completed_prompt(self):
        r = self.qc_ready(count=2); r.approve('确认', 1); r.generate_prompt(); r.next_segment()
        first_prompt = deepcopy(self.store.load('demo')['segments'][0]['final_prompt'])
        path = str(Path(self.tmp.name) / 'new.png'); Image.new('RGB', (8, 8), 'yellow').save(path)
        r.register_image('hero', [path])
        doc = self.store.load('demo')
        self.assertEqual(doc['segments'][0]['final_prompt'], first_prompt)
        self.assertTrue(AssetRegistry(doc['assets']).assets['hero'].user_confirmed_missing)
        self.assertFalse(AssetRegistry(doc['assets']).should_reask('hero'))

    def test_asset_update_reopens_gate_and_clears_old_approval(self):
        from agent_core import Asset
        r = self.qc_ready(); r.approve('确认', 1)
        r.reopen_segment_assets('用户补发了剧本需要的重要道具', {'assets': [Asset('lantern', 'prop').to_dict()]})
        self.assertEqual(r.status()['state'], 'CHECK_SEGMENT_ASSETS')
        self.assertEqual(r.check_segment_assets(), ['lantern'])
        self.assertIsNone(self.store.load('demo')['segments'][0]['approval'])
        with self.assertRaises(ValueError): r.generate_prompt()
        r.confirm_missing('lantern', '没有', ['手电：小林手持，正常尺度，商业动画风格。'])
        self.assertEqual(r.check_segment_assets(), [])
        r.submit_plan(plan()); r.run_qc()
        with self.assertRaises(ValueError): r.approve('确认', 1)
        r.approve('确认', 2); r.generate_prompt()

    def test_reopen_cannot_reset_confirmed_missing(self):
        r = self.qc_ready()
        with self.assertRaises(ValueError): r.reopen_segment_assets('更新资产', manifest())
        self.assertEqual(r.status()['state'], 'WAIT_USER_APPROVAL')
