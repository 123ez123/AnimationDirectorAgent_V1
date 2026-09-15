"""数据隔离、因果聚类和暂存版本机制测试；合成记录不代表艺术质量。"""
from copy import deepcopy
from pathlib import Path
import json
import shutil
import tempfile
import unittest
from unittest.mock import patch

from director_lab import datasets
from director_lab.clustering import clusters, engineer_packet
from director_lab.common import ROOT, PROJECT, JUDGES, digest, read, write
from director_lab.datasets import NoveltyIndex, frozen_cases, generate_cases
from director_lab.versions import Versions, file_manifest

# 独立于可重写的manifest固定五个输入，避免测试自己生成自己认可的哈希。
PINNED = {
    'comedy': 'd4958d4d10c55b980dec155852730b220c4ffdc02bb27f50298bf45e028f070d',
    'danger': '7fed9889bfc0e109214b70f5e1b6ff53624336038d789e709551d3260a1408b6',
    'dialogue': '4684ef0f6eb3712de3bc73401a1a0636f8b2d090b62196e9ad46e68f1440e889',
    'emotion': '68eb946a6318c10c611f0344fa679503f0049c27c2b6a0745eb4070c425e6bd2',
    'quiet': '106c3d3a32573c3fbe1f7f56a6810826641e11f857d985aa8e39646e8674096b',
}
STORY = ('阿舟在旧仓库等阿璃交还账本。阿舟：你答应日落前回来。阿璃：路被封了。'
         '阿舟把空袋放在桌边。阿璃承认自己把账本交给了巡查员。阿舟想要追问，'
         '门外却传来钟声。两人决定先去找巡查员，阿璃拿起空袋，阿舟关上仓库门。')
NEW_STORY = ('深海潜航员发现导航仪显示了两个相反的方向。她关闭仪表，用岩壁上的发光贝壳'
             '寻找回航标志。一条小鱼钻入通风管，她停下潜艇，打开侧舱让小鱼游走。'
             '海水把标志冲散，她收起地图，沿自己留下的缆绳返回母船。')


def failure(kind='idle_listener'):
    tax = read(ROOT / 'taxonomy.json')[kind]
    return {'type': kind, 'cause_code': tax['cause_code'], 'modules': tax['modules'],
            'cause': '机制测试共同原因：目标未延续；非实际艺术评判。', 'refs': ['/unused']}


def records(count=3, categories=None, judges=JUDGES[:2], kind='idle_listener', origin='EXPLORATION'):
    categories = categories or ['类别甲', '类别乙']
    return {f'opaque_{i}': {
        'status': 'COMPLETE',
        'case': {'case_id': f'opaque_{i}', 'category': categories[i % len(categories)],
                 'origin': origin, 'script': 'PRIVATE_SCRIPT_SENTINEL'},
        'director_packet': {'private': 'PRIVATE_DIRECTOR_SENTINEL'},
        'reviews': {j: {'failures': [failure(kind)], 'private': 'PRIVATE_JUDGE_SENTINEL'} for j in judges},
    } for i in range(count)}


class DatasetTests(unittest.TestCase):
    def test_five_complete_frozen_inputs_have_independent_pinned_hashes(self):
        cases = frozen_cases()
        self.assertEqual({c['case_id'] for c in cases}, set(PINNED))
        fields = {'case_id', 'title', 'script', 'profile', 'category', 'origin',
                  'assets_policy', 'human_gold_status'}
        for c in cases:
            self.assertEqual(set(c), fields)
            self.assertEqual(c['origin'], 'FROZEN_INPUT')
            self.assertEqual(c['human_gold_status'], 'UNREVIEWED')
            p = ROOT / 'datasets/frozen/scripts' / (c['case_id'] + '.txt')
            self.assertEqual(digest(p.read_bytes()), PINNED[c['case_id']])
            self.assertEqual(p.read_text(), c['script'])
            self.assertEqual(p.read_bytes(), (PROJECT / 'quality_eval/cases' / c['case_id'] / 'script.txt').read_bytes())

    def frozen_copy(self, temporary):
        root = Path(temporary)
        shutil.copytree(ROOT / 'datasets/frozen', root / 'datasets/frozen')
        return root, root / 'datasets/frozen'

    def test_rewriting_script_cases_and_manifest_still_fails_manifest_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, folder = self.frozen_copy(tmp)
            pin = digest((folder / 'manifest.json').read_bytes())
            cases = read(folder / 'cases.json')
            cases[0]['script'] += '\n篡改输入。'
            write(folder / 'cases.json', cases)
            script = folder / 'scripts' / (cases[0]['case_id'] + '.txt')
            script.write_text(cases[0]['script'])
            m = read(folder / 'manifest.json')
            for rel in m['files']:
                m['files'][rel] = digest((folder / rel).read_bytes())
            write(folder / 'manifest.json', m)
            with patch.object(datasets, 'ROOT', root), self.assertRaisesRegex(ValueError, 'manifest'):
                frozen_cases(pin)

    def test_extra_frozen_file_is_rejected_without_auto_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, folder = self.frozen_copy(tmp)
            (folder / 'old_answer.json').write_text('{}')
            with patch.object(datasets, 'ROOT', root), self.assertRaisesRegex(ValueError, '增加/删除'):
                frozen_cases()
            self.assertTrue((folder / 'old_answer.json').exists())

    def test_writer_receives_only_creation_conditions_not_private_rules_or_answers(self):
        class CaptureWriter:
            def __init__(self): self.calls = []
            def call(self, role, payload, instruction, schema):
                self.calls.append((role, deepcopy(payload), instruction, schema))
                return {'title': '机制测试原创输入', 'script': NEW_STORY,
                        'profile': 30, 'category': payload['category']}
        seeds = read(ROOT / 'datasets/adversarial_seeds.json')
        for phase in ('EXPLORATION', 'ADVERSARIAL'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                writer = CaptureWriter()
                index = NoveltyIndex(Path(tmp) / 'novelty.json')
                result = generate_cases(writer, index, phase, 1)
                role, payload, instruction, schema = writer.calls[0]
                allowed = {'task', 'category', 'random_seed', 'profile_options', 'external_assets', 'scene_scope'}
                if phase == 'ADVERSARIAL': allowed.add('scenario_constraints')
                self.assertEqual(set(payload), allowed)
                self.assertEqual(role, 'test_screenwriter')
                for j in JUDGES:
                    self.assertNotIn((ROOT / 'roles' / (j + '.md')).read_text(), instruction)
                for m in (PROJECT / 'modules').glob('*.md'):
                    self.assertNotIn(m.read_text(), instruction)
                self.assertNotIn('PRIVATE_', json.dumps(payload))
                if phase == 'ADVERSARIAL':
                    self.assertEqual(payload['scenario_constraints'], seeds[0]['scenario_constraints'])
                else: self.assertNotIn('scenario_constraints', payload)
                self.assertEqual(result[0]['origin'], phase)
                self.assertEqual(index.phases()[0]['input_hash'], digest(NEW_STORY))
                self.assertEqual(set(schema['properties']), {'title', 'script', 'profile', 'category'})

    def test_novelty_rejects_exact_whitespace_and_renamed_story_across_rounds(self):
        renamed = STORY.replace('阿舟', '郑远').replace('阿璃', '许青').replace('旧仓库', '维修室').replace('账本', '票据').replace('巡查员', '值班长')
        with tempfile.TemporaryDirectory() as tmp:
            index = NoveltyIndex(Path(tmp) / 'novelty.json')
            index.reserve({'case_id': 'round1', 'script': STORY}, 'EXPLORATION')
            # 重建对象模拟下一轮；已见全文哈希必须持久化。
            index = NoveltyIndex(index.path)
            for text in (STORY, ' \n'.join(STORY), renamed):
                with self.subTest(text=text), self.assertRaisesRegex(ValueError, '近重复'):
                    index.reserve({'case_id': 'round2', 'script': text}, 'ADVERSARIAL')
            index.reserve({'case_id': 'new', 'script': NEW_STORY}, 'ADVERSARIAL')
            self.assertEqual(len(index.phases()), 2)
            self.assertEqual(index.phases()[0]['input_hash'], digest(STORY))

    def test_generation_cannot_fill_a_new_round_with_seen_inputs(self):
        class RepeatingWriter:
            def call(self, role, payload, instruction, schema):
                return {'title': '重复机制样本', 'script': STORY, 'profile': 30, 'category': payload['category']}
        with tempfile.TemporaryDirectory() as tmp:
            index = NoveltyIndex(Path(tmp) / 'novelty.json')
            generate_cases(RepeatingWriter(), index, 'EXPLORATION', 1, attempts_max=2)
            with self.assertRaisesRegex(ValueError, '新颖度不足'):
                generate_cases(RepeatingWriter(), index, 'ADVERSARIAL', 1, attempts_max=2)
            self.assertEqual(len(index.phases()), 1)


class HumanCheckpointRecoveryTests(unittest.TestCase):
    """人工盲审首批输入持久化恢复；不模拟任何实际人工评分或批准。"""
    class Writer:
        def __init__(self, stories): self.stories = iter(stories); self.calls = []
        def call(self, role, payload, instruction, schema):
            self.calls.append(deepcopy(payload))
            return {'title': '合成人工输入机制测试', 'script': next(self.stories),
                    'profile': 30, 'category': payload['category']}

    def test_checkpoint_exception_after_reserve_restores_first_input_without_rewriting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'novelty.json'
            writer = self.Writer([STORY])
            def interrupted(_): raise RuntimeError('模拟reserve成功之后checkpoint中断')
            with self.assertRaisesRegex(RuntimeError, 'checkpoint中断'):
                generate_cases(writer, NoveltyIndex(path), 'HUMAN_GOLDEN', 2,
                               checkpoint=interrupted, cohort_id='cohort_a')
            first = read(path)[0]['case']
            self.assertEqual(read(path)[0]['cohort_id'], 'cohort_a')
            resumed_writer = self.Writer([NEW_STORY])
            checkpoints = []
            result = generate_cases(resumed_writer, NoveltyIndex(path), 'HUMAN_GOLDEN', 2,
                                    initial_cases=[], checkpoint=lambda rows: checkpoints.append(deepcopy(rows)),
                                    cohort_id='cohort_a')
            self.assertEqual(result[0], first)
            self.assertEqual(checkpoints[0], [first])
            self.assertEqual(len(writer.calls), 1)
            self.assertEqual(len(resumed_writer.calls), 1)
            self.assertEqual(result[1]['script'], NEW_STORY)
            # 恢复过程不向编剧暴露已接受旧题；仅更新下一个类别。
            self.assertEqual(resumed_writer.calls[0]['category'], datasets.CATEGORIES[1])
            self.assertNotIn(STORY, json.dumps(resumed_writer.calls, ensure_ascii=False))

    def test_completed_reserve_before_checkpoint_failure_can_resume_with_zero_writer_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            index = NoveltyIndex(Path(tmp) / 'novelty.json')
            def interrupted(_): raise ValueError('模拟checkpoint磁盘异常')
            with self.assertRaisesRegex(ValueError, '磁盘异常'):
                generate_cases(self.Writer([STORY]), index, 'HUMAN_GOLDEN', 1,
                               checkpoint=interrupted, cohort_id='cohort_a')
            writer = self.Writer([])
            result = generate_cases(writer, NoveltyIndex(index.path), 'HUMAN_GOLDEN', 1,
                                    initial_cases=[], cohort_id='cohort_a')
            self.assertEqual(result, [read(index.path)[0]['case']])
            self.assertEqual(writer.calls, [])

    def test_different_cohort_cannot_resume_or_take_previous_cohort_questions(self):
        with tempfile.TemporaryDirectory() as tmp:
            index = NoveltyIndex(Path(tmp) / 'novelty.json')
            old = generate_cases(self.Writer([STORY]), index, 'HUMAN_GOLDEN', 1, cohort_id='cohort_a')
            writer = self.Writer([NEW_STORY])
            with self.assertRaisesRegex(ValueError, '前缀'):
                generate_cases(writer, index, 'HUMAN_GOLDEN', 1, initial_cases=old, cohort_id='cohort_b')
            self.assertEqual(writer.calls, [])
            fresh = generate_cases(writer, index, 'HUMAN_GOLDEN', 1, cohort_id='cohort_b')
            self.assertNotEqual(fresh[0]['case_id'], old[0]['case_id'])
            self.assertEqual(fresh[0]['script'], NEW_STORY)
            self.assertEqual(index.accepted_human_cases('cohort_a'), old)
            self.assertEqual(index.accepted_human_cases('cohort_b'), fresh)

    def test_initial_checkpoint_must_be_exact_prefix_and_cannot_drop_reserved_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            index = NoveltyIndex(Path(tmp) / 'novelty.json')
            accepted = generate_cases(self.Writer([STORY, NEW_STORY]), index,
                                      'HUMAN_GOLDEN', 2, cohort_id='cohort_a')
            changed = deepcopy(accepted[:1]); changed[0]['title'] = '篡改题目'
            for initial in ([accepted[1]], list(reversed(accepted)), changed):
                writer = self.Writer([])
                with self.subTest(initial=initial), self.assertRaisesRegex(ValueError, '前缀'):
                    generate_cases(writer, index, 'HUMAN_GOLDEN', 2,
                                   initial_cases=initial, cohort_id='cohort_a')
                self.assertEqual(writer.calls, [])
            result = generate_cases(self.Writer([]), index, 'HUMAN_GOLDEN', 2,
                                    initial_cases=accepted[:1], cohort_id='cohort_a')
            self.assertEqual(result, accepted)

    def test_reserve_valueerror_is_not_swallowed_or_replaced_with_another_question(self):
        for phase in ('HUMAN_GOLDEN', 'EXPLORATION'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                index = NoveltyIndex(Path(tmp) / 'novelty.json')
                writer = self.Writer([STORY, NEW_STORY])
                kwargs = {'cohort_id': 'cohort_a'} if phase == 'HUMAN_GOLDEN' else {}
                with patch.object(index, 'reserve', side_effect=ValueError('模拟持久化合同异常')):
                    with self.assertRaisesRegex(ValueError, '持久化合同异常'):
                        generate_cases(writer, index, phase, 1, **kwargs)
                self.assertEqual(len(writer.calls), 1)
                self.assertEqual(index.phases(), [])

    def test_human_near_duplicate_stops_and_other_partitions_cannot_claim_cohort(self):
        with tempfile.TemporaryDirectory() as tmp:
            index = NoveltyIndex(Path(tmp) / 'novelty.json')
            generate_cases(self.Writer([STORY]), index, 'EXPLORATION', 1)
            writer = self.Writer([STORY, NEW_STORY])
            with self.assertRaisesRegex(ValueError, '近重复'):
                generate_cases(writer, index, 'HUMAN_GOLDEN', 1, cohort_id='cohort_a')
            self.assertEqual(len(writer.calls), 1)
            self.assertEqual(index.accepted_human_cases('cohort_a'), [])
            with self.assertRaisesRegex(ValueError, '只有人工'):
                generate_cases(self.Writer([]), index, 'ADVERSARIAL', 1, cohort_id='cohort_a')


class ClusterTests(unittest.TestCase):
    def setUp(self): self.config = read(ROOT / 'config.json')

    def test_single_case_single_judge_or_single_category_cannot_authorize_rule(self):
        samples = (records(1), records(3, judges=JUDGES[:1]), records(3, categories=['唯一类别']))
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertFalse(any(c['eligible_for_rule'] for c in clusters(sample, self.config)))

    def test_three_cases_two_categories_two_independent_judges_qualify(self):
        c = clusters(records(), self.config)
        self.assertEqual(len(c), 1)
        self.assertTrue(c[0]['eligible_for_rule'])
        self.assertEqual(c[0]['distinct_cases'], 3)
        self.assertEqual(len(c[0]['categories']), 2)
        self.assertTrue(all(len(s['judges']) == 2 for s in c[0]['support']))

    def test_disagreeing_types_do_not_count_as_two_judge_agreement(self):
        sample = records()
        for c in sample.values(): c['reviews'][JUDGES[1]]['failures'] = [failure('emotion_label_only')]
        self.assertEqual(clusters(sample, self.config), [])

    def test_human_golden_never_enters_clusters_even_with_matching_failures(self):
        sample = records()
        sample.update({'holdout_' + cid: r for cid, r in records(origin='HUMAN_GOLDEN').items()})
        result = clusters(sample, self.config)
        self.assertEqual(result[0]['distinct_cases'], 3)
        self.assertFalse(any(cid.startswith('holdout_') for c in result for cid in c['case_ids']))
        self.assertEqual(clusters(records(origin='HUMAN_GOLDEN'), self.config), [])

    def test_type_and_cause_code_are_strict(self):
        for field, value in (('cause_code', 'invented_cause'), ('type', 'invented_type')):
            sample = records()
            sample['opaque_0']['reviews'][JUDGES[0]]['failures'][0][field] = value
            with self.subTest(field=field), self.assertRaises((ValueError, KeyError)):
                clusters(sample, self.config)

    def test_engineer_packet_only_aggregates_causes_ids_and_related_original_modules(self):
        c = clusters(records(), self.config)
        packet = engineer_packet(c, PROJECT)
        self.assertEqual(set(packet), {'clusters', 'related_modules'})
        self.assertEqual(set(packet['related_modules']), {'modules/04_PERFORMANCE_DIRECTING.md'})
        self.assertEqual(packet['clusters'][0]['case_ids'], ['opaque_0', 'opaque_1', 'opaque_2'])
        serialized = json.dumps(packet, ensure_ascii=False)
        for sentinel in ('PRIVATE_SCRIPT_SENTINEL', 'PRIVATE_JUDGE_SENTINEL', 'PRIVATE_DIRECTOR_SENTINEL'):
            self.assertNotIn(sentinel, serialized)
        self.assertNotIn('reviews', packet['clusters'][0])
        self.assertNotIn('support', packet['clusters'][0])
        module = packet['related_modules']['modules/04_PERFORMANCE_DIRECTING.md']
        self.assertEqual(module['text'], (PROJECT / 'modules/04_PERFORMANCE_DIRECTING.md').read_text())
        self.assertEqual(module['sha256'], digest((PROJECT / 'modules/04_PERFORMANCE_DIRECTING.md').read_bytes()))
        with self.assertRaises(ValueError): engineer_packet(clusters(records(1), self.config), PROJECT)


class VersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = read(ROOT / 'config.json')
        self.core_before = file_manifest(PROJECT)
        self.versions = Versions(Path(self.tmp.name) / 'lab')
        self.state = self.versions.initialize()
        self.eligible = clusters(records(), self.config)

    def tearDown(self):
        # 每项机制测试都保证原工程模块、核心代码没有被暂存流程改写。
        self.assertEqual(file_manifest(PROJECT), self.core_before)

    def patch_for(self, kind=None):
        if kind: self.eligible = clusters(records(kind=kind), self.config)
        module = self.eligible[0]['modules'][0]
        p = self.versions.snapshot() / module
        old = next(line for line in p.read_text().splitlines() if line.strip() and p.read_text().count(line) == 1)
        return {'cluster_ids': [self.eligible[0]['cluster_id']],
                'changes': [{'module': module, 'before_sha256': digest(p.read_bytes()),
                             'old_text': old, 'new_text': old + '（机制测试候选说明）', 'reason': '机制测试共同原因'}],
                'applicability': ['仅机制测试'], 'counterexamples': ['不适用于艺术质量结论'],
                'validation_cases': ['opaque_0', 'opaque_1', 'opaque_2']}

    def test_initialize_uses_original_frozen_rollback_copy_and_pins_hashes(self):
        p = self.versions.snapshot()
        self.assertNotEqual(p, PROJECT)
        self.assertEqual(self.state['active'], self.state['baseline'])
        self.assertEqual(file_manifest(p), self.core_before)
        self.assertEqual(self.state['versions'][self.state['baseline']]['content_hash'], digest(file_manifest(p)))
        self.assertEqual(self.state['frozen_dataset_hash'], digest((ROOT / 'datasets/frozen/manifest.json').read_bytes()))
        with self.assertRaises(ValueError): self.versions.initialize()

    def test_candidate_changes_only_related_staged_module_and_keeps_active_pointer(self):
        change = self.patch_for()
        vid = self.versions.propose(change, self.eligible, self.config)
        state = self.versions.state()
        self.assertEqual(state['active'], self.state['active'])
        self.assertEqual(state['versions'][vid]['status'], 'STAGED')
        candidate = self.versions.snapshot(vid)
        self.assertNotEqual(candidate, self.versions.snapshot())
        difference = {p for p, sha in file_manifest(candidate).items() if sha != self.core_before[p]}
        self.assertEqual(difference, {change['changes'][0]['module']})

    def test_forged_singleton_eligible_flag_cannot_authorize_patch(self):
        fake = clusters(records(1), self.config)
        fake[0]['eligible_for_rule'] = True
        change = self.patch_for()
        change['cluster_ids'] = [fake[0]['cluster_id']]
        with self.assertRaisesRegex(ValueError, '跨例跨类别'):
            self.versions.propose(change, fake, self.config)

    def test_unrelated_module_and_more_than_two_modules_are_rejected(self):
        change = self.patch_for()
        change['changes'][0]['module'] = 'modules/05_CAMERA_DIRECTING.md'
        with self.assertRaisesRegex(ValueError, '相关模块'):
            self.versions.propose(change, self.eligible, self.config)
        all_clusters = clusters(records(kind='missing_subtext'), self.config) + clusters(records(kind='average_cuts'), self.config)
        change = self.patch_for()
        change['cluster_ids'] = [c['cluster_id'] for c in all_clusters]
        change['changes'] = []
        for module in ('modules/01_SCRIPT_ANALYSIS.md', 'modules/04_PERFORMANCE_DIRECTING.md', 'modules/05_CAMERA_DIRECTING.md'):
            p = self.versions.snapshot() / module
            old = next(x for x in p.read_text().splitlines() if x and p.read_text().count(x) == 1)
            change['changes'].append({'module': module, 'before_sha256': digest(p.read_bytes()),
                                      'old_text': old, 'new_text': old + '测试', 'reason': '机制测试'})
        with self.assertRaisesRegex(ValueError, '模块预算'):
            self.versions.propose(change, all_clusters, self.config)

    def test_changed_character_and_net_growth_budgets_are_independent(self):
        for budget in ('changed_characters_max', 'net_growth_max'):
            change = self.patch_for()
            change['changes'][0]['new_text'] = '新' * (self.config['patch'][budget] + len(change['changes'][0]['old_text']) + 1)
            if budget == 'net_growth_max': self.assertLess(sum(len(c['old_text']) + len(c['new_text']) for c in change['changes']), self.config['patch']['changed_characters_max'])
            with self.subTest(budget=budget), self.assertRaisesRegex(ValueError, '字符预算|规则净增'):
                self.versions.propose(change, self.eligible, self.config)

    def test_total_growth_budget_compares_against_original_baseline(self):
        # 建立合法指纹的已有活动版本夹具，专测累计预算，不伪造真实回归通过宣称。
        state = self.versions.state()
        base = self.versions.snapshot()
        previous = self.versions.root / 'versions/fixture_parent/AnimationDirectorAgent_V1'
        shutil.copytree(base, previous)
        module = previous / 'modules/04_PERFORMANCE_DIRECTING.md'
        module.chmod(0o644)
        module.write_text(module.read_text() + '\n' + '累' * 1550)
        manifest = file_manifest(previous)
        state['versions']['fixture_parent'] = {'path': str(previous), 'manifest': manifest,
            'content_hash': digest(manifest), 'parent': state['baseline'], 'status': 'MECHANISM_FIXTURE'}
        state['active'] = 'fixture_parent'
        self.versions.save(state)
        change = self.patch_for()
        change['changes'][0]['new_text'] = change['changes'][0]['old_text'] + '增' * 100
        with self.assertRaisesRegex(ValueError, '累计'):
            self.versions.propose(change, self.eligible, self.config)

    def test_quota_and_old_text_sha_exactness_are_enforced(self):
        mutations = [('quota', lambda c: c.update(new_text='每段必须至少一个POV镜头')),
                     ('hash', lambda c: c.update(before_sha256='0' * 64)),
                     ('missing', lambda c: c.update(old_text='不存在的原文唯一标记')),
                     ('ambiguous', lambda c: c.update(old_text='。')),
                     ('no_change', lambda c: c.update(new_text=c['old_text']))]
        for name, mutate in mutations:
            change = self.patch_for()
            mutate(change['changes'][0])
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, '配额|原文/指纹'):
                self.versions.propose(change, self.eligible, self.config)

    def test_patch_must_rerun_all_support_cases(self):
        change = self.patch_for()
        change['validation_cases'] = ['opaque_0']
        with self.assertRaisesRegex(ValueError, '所有支撑'):
            self.versions.propose(change, self.eligible, self.config)

    def test_without_sealed_regression_evidence_merge_is_rejected(self):
        vid = self.versions.propose(self.patch_for(), self.eligible, self.config)
        with self.assertRaisesRegex(ValueError, '封存回归'):
            self.versions.decide(vid, {'passed': True}, '0' * 64)
        self.assertEqual(self.versions.state()['active'], self.state['active'])
        self.assertEqual(self.versions.state()['versions'][vid]['status'], 'STAGED')

    def test_sealed_rejection_rolls_back_without_changing_active_or_core(self):
        vid = self.versions.propose(self.patch_for(), self.eligible, self.config)
        candidate = self.versions.state()['versions'][vid]
        decision = {'passed': False, 'reasons': ['机制测试：执行错误导致拒绝；无艺术评分。']}
        ids = [c['case_id'] for c in frozen_cases()] + candidate['failed_ids']
        error_records = {cid: {'status': 'ERROR', 'error': 'MECHANISM_TEST_ONLY'} for cid in ids}
        report = {'version': vid, 'parent_version': candidate['parent'],
                  'content_hash': candidate['content_hash'], 'decision': decision,
                  'expected_ids': ids, 'failed_ids': candidate['failed_ids'],
                  'parent': error_records, 'candidate': error_records}
        report_path = self.versions.root / 'regressions' / vid / 'report.json'
        write(report_path, report)
        state = self.versions.decide(vid, decision, digest(report_path.read_bytes()))
        self.assertEqual(state['active'], self.state['active'])
        self.assertEqual(state['versions'][vid]['status'], 'REJECTED_ROLLED_BACK')
        self.assertEqual(file_manifest(self.versions.snapshot()), self.core_before)
        self.assertNotEqual(file_manifest(self.versions.snapshot(vid)), self.core_before)


if __name__ == '__main__':
    unittest.main()
