"""只检验合同/门禁机制；合成分数和PASS不是艺术质量、专家评价或成片证据。"""
from copy import deepcopy
import unittest

from jsonschema.exceptions import ValidationError

from director_lab.common import DIMENSIONS, JUDGES, ROOT, read, validate
from director_lab.contracts import SEMANTIC_HARD, clean_packet, validate_judgment
from director_lab.gates import case_metrics, release_gate, regression_gate


def packet_fixture():
    # 各维分别引用可读内容，避免六维只引用一个“通过”宣言的假证据。
    plan = {
        'performance': {'甲': {'action_chain': '甲伸手取杯，中途看到裂口而收手。',
                             'expression_change': '甲视线停在裂口，抿嘴后把杯子放远。',
                             'silent_reaction': '乙仍看着杯子，等甲收手后才询问。'}},
        'shots': [{'composition': '杯口在前景，甲的手和视线同时可见。',
                   'motivation': '先让观众看到甲察觉裂口，再看到收手。'}],
        'timing': ['前两秒伸手，第三秒停住，余下两秒收手。'],
        'continuity': {'start': '杯在桌左侧，甲右手空着。',
                       'end': '杯仍在桌左侧，甲右手收回。'},
    }
    return {'script': '机制测试故事：甲拿杯，发现裂口后收手，乙询问。',
            'segments': [{'segment_id': 'S01', 'script_span': [0, 24],
                          'duration_sec': 5, 'director_plan': plan}]}


REFS = {
    'performance': '/segments/0/director_plan/performance/甲/action_chain',
    'expression_subtext': '/segments/0/director_plan/performance/甲/expression_change',
    'cinematography': '/segments/0/director_plan/shots/0/composition',
    'timing': '/segments/0/director_plan/timing/0',
    'human_feel': '/segments/0/director_plan/performance/甲/silent_reaction',
    'continuity': '/segments/0/director_plan/continuity/end',
}


def judgment_fixture(score=4.5, smell=0, verdict='PASS'):
    return {
        'verdict': verdict, 'scores': {d: score for d in DIMENSIONS},
        'ai_smell': smell,
        'evidence': [{'dimension': d, 'refs': [REFS[d]],
                      'reason': '机制测试引用：该处包含本维相关可执行内容，不是实际艺术判断。'}
                     for d in DIMENSIONS],
        'failures': [], 'hard_checks': {h: 'PASS' for h in SEMANTIC_HARD},
        'hard_evidence': [{'check': h, 'refs': [REFS['cinematography']],
                           'reason': '仅测试硬规则证据结构，非实际艺术通过。'}
                          for h in SEMANTIC_HARD],
    }


def case_fixture(score=4.5, smell=0, pass_count=3, hard=True, dims=None):
    reviews = {j: judgment_fixture(score, smell,
                                   'PASS' if i < pass_count else 'FAIL')
               for i, j in enumerate(JUDGES)}
    if dims:
        for r in reviews.values():
            r['scores'].update(dims)
    return {'status': 'COMPLETE', 'metrics': case_metrics(reviews, hard),
            'input_hash': 'frozen-mechanism-input', 'judge_policy_hash': 'same-contract',
            'executor_identity': {'model': 'mechanism-fixture', 'temperature': 0}}


class JudgmentContractTests(unittest.TestCase):
    def test_real_schema_accepts_complete_boundary_scores(self):
        for value in (1, 4.3, 5):
            for smell in (0, 5):
                with self.subTest(value=value, smell=smell):
                    result = judgment_fixture(value, smell)
                    self.assertEqual(validate_judgment(result, packet_fixture()), result)

    def test_schema_rejects_missing_extra_and_out_of_range_dimensions(self):
        bad_results = []
        r = judgment_fixture(); del r['scores']['timing']; bad_results.append(r)
        r = judgment_fixture(); r['scores']['invented_dimension'] = 5; bad_results.append(r)
        for value in (0.999, 5.001, True, '4.5', float('nan'), float('inf')):
            r = judgment_fixture(); r['scores']['performance'] = value; bad_results.append(r)
        for r in bad_results:
            with self.subTest(scores=r['scores']):
                with self.assertRaises((ValueError, ValidationError)):
                    validate('judgment', r)

    def test_ai_smell_must_be_finite_integer_zero_to_five(self):
        for value in (-1, 6, 1.1, True, float('nan'), float('inf')):
            with self.subTest(value=value):
                r = judgment_fixture(); r['ai_smell'] = value
                with self.assertRaises((ValueError, ValidationError)):
                    validate('judgment', r)

    def test_every_dimension_requires_distinct_coverage_and_real_pointer(self):
        r = judgment_fixture(); r['evidence'][-1] = deepcopy(r['evidence'][0])
        with self.assertRaises(ValueError):
            validate_judgment(r, packet_fixture())
        for ref in ('/segments/99/director_plan/timing/0', '/segments/0/director_plan/missing',
                    '/script', '/', '/segments/0/director_plan/qc_passed'):
            with self.subTest(ref=ref):
                r = judgment_fixture(); r['evidence'][0]['refs'] = [ref]
                with self.assertRaises(ValueError):
                    validate_judgment(r, packet_fixture())
        p = packet_fixture()
        p['segments'][0]['director_plan']['performance']['甲']['expression_change'] = ''
        with self.assertRaises(ValueError):
            validate_judgment(judgment_fixture(), p)

    def test_self_qc_cannot_be_quality_evidence_even_when_present(self):
        p = packet_fixture()
        for name in ('qc_passed', 'qc_review', 'qc_report', 'director_reason', 'user_decisions'):
            with self.subTest(name=name):
                p['segments'][0]['director_plan'][name] = '作者自称很好'
                r = judgment_fixture()
                r['evidence'][0]['refs'] = ['/segments/0/director_plan/' + name]
                with self.assertRaises(ValueError):
                    validate_judgment(r, p)

    def test_packet_metadata_cannot_replace_actual_director_content_evidence(self):
        for ref in ('/segments/0/segment_id', '/segments/0/duration_sec',
                    '/segments/0/director_plan', '/segments/0/director_plan/unknown_field'):
            with self.subTest(ref=ref):
                p = packet_fixture()
                p['segments'][0]['director_plan']['unknown_field'] = '关键词POV Dutch angle'
                r = judgment_fixture(); r['evidence'][0]['refs'] = [ref]
                with self.assertRaises(ValueError):
                    validate_judgment(r, p)

    def test_clean_packet_blinds_identity_and_self_assertions_without_mutating_source(self):
        p = packet_fixture()['segments'][0]['director_plan']
        for name in ('qc_passed', 'qc_review', 'qc_report', 'director_reason', 'user_decisions'):
            p[name] = '私有声明'
        doc = {'script': '机制测试', 'version': '候选身份', 'judge_scores': [5, 5, 5],
               'segments': [{'segment_id': 'S01', 'script_span': [0, 4],
                             'estimated_duration_sec': 5, 'director_plan': p,
                             'user_approved': True, 'qc_report': '自审通过'}]}
        before = deepcopy(doc)
        result = clean_packet(doc)
        self.assertEqual(doc, before)
        self.assertEqual(set(result), {'script', 'segments'})
        self.assertEqual(set(result['segments'][0]),
                         {'segment_id', 'script_span', 'duration_sec', 'director_plan'})
        for name in ('qc_passed', 'qc_review', 'qc_report', 'director_reason', 'user_decisions'):
            self.assertNotIn(name, result['segments'][0]['director_plan'])
        self.assertEqual(result['segments'][0]['director_plan']['timing'], p['timing'])
        doc['segments'][0]['director_plan'] = None
        with self.assertRaises(ValueError):
            clean_packet(doc)

    def test_hard_fail_cannot_claim_pass(self):
        r = judgment_fixture(); r['hard_checks']['story_integrity'] = 'FAIL'
        with self.assertRaises(ValueError):
            validate_judgment(r, packet_fixture())

    def test_all_semantic_hard_checks_require_actual_evidence(self):
        r = judgment_fixture(); r['hard_evidence'][-1] = deepcopy(r['hard_evidence'][0])
        with self.assertRaises(ValueError):
            validate_judgment(r, packet_fixture())
        for ref in ('/missing_script', '/segments/99/director_plan/timing/0',
                    '/segments/0/director_plan/qc_passed'):
            with self.subTest(ref=ref):
                r = judgment_fixture(); r['hard_evidence'][0]['refs'] = [ref]
                with self.assertRaises(ValueError):
                    validate_judgment(r, packet_fixture())

    def test_failure_taxonomy_requires_matching_cause(self):
        r = judgment_fixture(verdict='FAIL')
        r['failures'] = [{'type': 'idle_listener',
                          'cause_code': 'listener_goal_not_carried_into_body',
                          'modules': ['modules/04_PERFORMANCE_DIRECTING.md'],
                          'refs': [REFS['human_feel']], 'cause': '机制测试：非说话者没有持续目标。'}]
        validate_judgment(r, packet_fixture())
        r['failures'][0]['cause_code'] = 'technique_selected_before_dramatic_reason'
        with self.assertRaises(ValueError):
            validate_judgment(r, packet_fixture())


class ReleaseGateTests(unittest.TestCase):
    def setUp(self):
        self.config = read(ROOT / 'config.json')

    def gate(self, cases, expected=None):
        return release_gate(cases, list(cases) if expected is None else expected, self.config)

    def test_overall_exact_boundary_and_just_below(self):
        self.assertTrue(self.gate({'A': case_fixture(4.3)})['passed'])
        self.assertFalse(self.gate({'A': case_fixture(4.3 - 0.0001)})['passed'])

    def test_specialty_boundaries_are_independent_of_high_overall(self):
        for dim, minimum in (('performance', 4.0), ('cinematography', 4.0), ('human_feel', 4.2)):
            with self.subTest(dimension=dim):
                self.assertTrue(self.gate({'A': case_fixture(4.5, dims={dim: minimum})})['passed'])
                self.assertFalse(self.gate({'A': case_fixture(4.5, dims={dim: minimum - 0.0001})})['passed'])

    def test_case_floor_two_of_three_and_all_hard_are_independent(self):
        cases = {'A': case_fixture(3.5), 'B': case_fixture(5), 'C': case_fixture(5)}
        self.assertTrue(self.gate(cases)['passed'])
        cases['A'] = case_fixture(3.5 - 0.0001)
        self.assertFalse(self.gate(cases)['passed'])
        self.assertTrue(self.gate({'A': case_fixture(pass_count=2)})['passed'])
        self.assertFalse(self.gate({'A': case_fixture(pass_count=1)})['passed'])
        cases = {'A': case_fixture(5), 'B': case_fixture(5, hard=False)}
        result = self.gate(cases)
        self.assertFalse(result['passed'])
        self.assertEqual(result['metrics']['hard_pass_rate'], 0.5)

    def test_smell_mean_and_exclusive_case_max_boundaries(self):
        cases = {str(i): case_fixture(smell=s) for i, s in enumerate((2, 1, 0))}
        self.assertTrue(self.gate(cases)['passed'])
        self.assertEqual(self.gate(cases)['metrics']['ai_smell_mean'], 1)
        cases['2'] = case_fixture(smell=1)
        self.assertFalse(self.gate(cases)['passed'])
        cases = {str(i): case_fixture(smell=s) for i, s in enumerate((3, 0, 0))}
        result = self.gate(cases)
        self.assertEqual(result['metrics']['ai_smell_mean'], 1)
        self.assertFalse(result['passed'])

    def test_single_judge_severe_smell_is_not_averaged_away(self):
        reviews = {j: judgment_fixture(smell=3 if i == 0 else 0)
                   for i, j in enumerate(JUDGES)}
        metrics = case_metrics(reviews, True)
        self.assertEqual(metrics['ai_smell'], 3)
        cases = {'A': {'status': 'COMPLETE', 'metrics': metrics},
                 'B': case_fixture(), 'C': case_fixture()}
        self.assertEqual(self.gate(cases)['metrics']['ai_smell_mean'], 1)
        self.assertFalse(self.gate(cases)['passed'])

    def test_empty_missing_extra_incomplete_and_error_never_release(self):
        for cases, expected in (({}, []), ({'A': case_fixture()}, ['A', 'B']),
                                ({'A': case_fixture(), 'B': case_fixture()}, ['A']),
                                ({'A': {'status': 'ERROR', 'metrics': None}}, ['A']),
                                ({'A': {'status': 'PENDING', 'metrics': None}}, ['A'])):
            with self.subTest(cases=cases, expected=expected):
                self.assertFalse(self.gate(cases, expected)['passed'])
        with self.assertRaises(ValueError):
            case_metrics({JUDGES[0]: judgment_fixture()}, True)


class RegressionGateTests(unittest.TestCase):
    def setUp(self):
        self.config = read(ROOT / 'config.json')
        self.parent = {'failed': case_fixture(4.0), 'stable': case_fixture(4.0)}
        self.candidate = {'failed': case_fixture(4.1), 'stable': case_fixture(4.0)}

    def gate(self, parent=None, candidate=None, failed_ids=None):
        return regression_gate(self.parent if parent is None else parent,
                               self.candidate if candidate is None else candidate,
                               ['failed', 'stable'], self.config,
                               ['failed'] if failed_ids is None else failed_ids)

    def test_exact_default_overall_and_failed_gain_pass(self):
        result = self.gate()
        self.assertTrue(result['passed'], result)
        self.assertAlmostEqual(result['overall_gain'], 0.05)
        self.assertAlmostEqual(result['failed_cases_gain'], 0.10)

    def test_same_input_contract_and_executor_identity_required(self):
        for key in ('input_hash', 'judge_policy_hash', 'executor_identity'):
            with self.subTest(key=key):
                candidate = deepcopy(self.candidate)
                candidate['failed'][key] = 'changed-identity'
                self.assertFalse(self.gate(candidate=candidate)['passed'])

    def test_failed_rerun_list_and_full_coverage_are_required(self):
        self.assertFalse(self.gate(failed_ids=[])['passed'])
        self.assertFalse(self.gate(failed_ids=['never-tested'])['passed'])
        self.assertFalse(self.gate(candidate={'failed': case_fixture(5)})['passed'])
        c = deepcopy(self.candidate); c['stable']['status'] = 'ERROR'
        self.assertFalse(self.gate(candidate=c)['passed'])

    def test_each_dimension_drop_is_rejected_even_if_overall_and_failed_set_improve(self):
        for dim in DIMENSIONS:
            with self.subTest(dimension=dim):
                c = {'failed': case_fixture(4.8),
                     'stable': case_fixture(4.5, dims={dim: 3.8499})}
                result = self.gate(candidate=c)
                self.assertFalse(result['passed'], result)
                self.assertTrue(any(dim in reason for reason in result['reasons']))

    def test_bad_case_drop_cannot_be_hidden_by_other_case_gain(self):
        c = {'failed': case_fixture(4.8), 'stable': case_fixture(3.7999)}
        result = self.gate(candidate=c)
        self.assertFalse(result['passed'])
        self.assertTrue(any('单例明显回退' in r for r in result['reasons']))

    def test_allowed_drop_boundary_does_not_itself_reject(self):
        c = {'failed': case_fixture(4.5),
             'stable': case_fixture(4.0, dims={'performance': 3.85})}
        self.assertTrue(self.gate(candidate=c)['passed'])

    def test_hard_failure_or_any_smell_increase_rejects(self):
        c = deepcopy(self.candidate); c['stable']['metrics']['hard_passed'] = False
        self.assertFalse(self.gate(candidate=c)['passed'])
        c = deepcopy(self.candidate); c['stable']['metrics']['ai_smell'] = 1
        self.assertFalse(self.gate(candidate=c)['passed'])

    def test_original_two_of_three_pass_case_cannot_become_failure_despite_score_gain(self):
        c = {'failed': case_fixture(4.5), 'stable': case_fixture(4.5, pass_count=1)}
        result = self.gate(candidate=c)
        self.assertFalse(result['passed'], result)
        self.assertTrue(any('Judge' in r or 'PASS' in r or '变' in r
                            for r in result['reasons']))

    def test_neither_overall_gain_nor_failed_set_gain_can_replace_the_other(self):
        c = {'failed': case_fixture(4.1), 'stable': case_fixture(3.99)}
        result = self.gate(candidate=c)
        self.assertFalse(result['passed'])
        self.assertTrue(any('整体提升不足' in r for r in result['reasons']))
        c = {'failed': case_fixture(4.099), 'stable': case_fixture(4.5)}
        result = self.gate(candidate=c)
        self.assertFalse(result['passed'])
        self.assertTrue(any('共同失败原因' in r for r in result['reasons']))


if __name__ == '__main__':
    unittest.main()
