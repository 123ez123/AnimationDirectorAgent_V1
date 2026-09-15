"""证据防篡改机制测试；虚构分数仅推动门禁，不代表导演或艺术质量。"""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from director_lab import contracts
from director_lab.common import ROOT, DIMENSIONS, digest, read, write
from director_lab.contracts import judge_policy_hash, verify_case_record
from director_lab.datasets import frozen_cases
from director_lab.gates import case_metrics, regression_gate
from director_lab.hard_rules import hard_evidence
from director_lab.versions import Versions, file_manifest
from director_lab.workflow import FrozenWorkflow
from director_lab_tests.test_workflow_and_human import SyntheticActor, case, scored
from director_lab_tests.test_datasets_clustering_versions import records
from director_lab.clustering import clusters


class JsonAndPolicyEvidenceTests(unittest.TestCase):
    def test_read_rejects_duplicate_keys_at_every_depth(self):
        examples = ['{"passed":false,"passed":true}',
                    '{"report":{"decision":"REJECT","decision":"APPROVE"}}',
                    '{"reviews":[{"score":1,"score":5}]}',
                    '{"passed":false,"p\\u0061ssed":true}']
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'untrusted.json'
            for text in examples:
                with self.subTest(text=text):
                    path.write_text(text)
                    with self.assertRaisesRegex(ValueError, '重复键'):
                        read(path)

    def test_judge_policy_hash_covers_taxonomy_and_judgment_schema(self):
        original_read = contracts.read
        baseline = judge_policy_hash()
        for target in (ROOT / 'taxonomy.json', ROOT / 'schemas/judgment.schema.json'):
            def changed_read(path):
                result = deepcopy(original_read(path))
                if Path(path) == target:
                    result['mechanism_test_changed_policy'] = 'TEST_ONLY'
                return result
            with self.subTest(target=target), patch.object(contracts, 'read', side_effect=changed_read):
                self.assertNotEqual(judge_policy_hash(), baseline)
            self.assertEqual(judge_policy_hash(), baseline)


class CompleteRuntimeEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 真正执行冻结worker、原QC、资产门与逐段状态链；模型回答仍是机制夹具。
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            versions = Versions(root / 'lab')
            versions.initialize()
            workflow = FrozenWorkflow(versions.snapshot(), root / 'run', SyntheticActor(),
                                      read(ROOT / 'config.json'), 'SYNTHETIC_TEST_ONLY')
            cls.record = workflow.run_case(case())
            if cls.record['status'] != 'COMPLETE':
                raise AssertionError(cls.record.get('error'))
            verify_case_record(cls.record)

    def test_complete_record_keeps_actual_runtime_and_recomputed_hard_evidence(self):
        record = deepcopy(self.record)
        self.assertEqual(record['runtime_document']['state']['state'], 'PROJECT_COMPLETE')
        self.assertEqual(record['hard_report'], hard_evidence(record['runtime_document']))
        self.assertEqual(len(record['runtime_document']['segments']), 2)
        self.assertFalse(record['hard_report']['production_confirmation_used'])
        verify_case_record(record)

    def test_complete_without_runtime_document_cannot_use_saved_passed_summary(self):
        for value in ('REMOVE', None, {}):
            record = deepcopy(self.record)
            if value == 'REMOVE': record.pop('runtime_document')
            else: record['runtime_document'] = value
            self.assertTrue(record['hard_report']['passed'])
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, '运行时证据'):
                verify_case_record(record)

    def test_changing_only_hard_passed_summary_is_rejected_even_if_metrics_follow_it(self):
        record = deepcopy(self.record)
        record['hard_report']['passed'] = False
        record['metrics'] = case_metrics(record['reviews'], False)
        with self.assertRaisesRegex(ValueError, '硬规则摘要'):
            verify_case_record(record)

    def test_corrupt_qc_and_forge_new_runtime_hash_still_cannot_assert_hard_passed(self):
        record = deepcopy(self.record)
        record['runtime_document']['segments'][0]['qc_report'] = None
        # 攻击者连同doc哈希更新摘要，却把真实失败强行写成通过。
        report = hard_evidence(record['runtime_document'])
        self.assertFalse(report['passed'])
        record['hard_report'] = {**report, 'passed': True}
        record['metrics'] = case_metrics(record['reviews'], True)
        with self.assertRaisesRegex(ValueError, '硬规则摘要'):
            verify_case_record(record)


class SealedEngineeringLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = read(ROOT / 'config.json')
        self.versions = Versions(Path(self.tmp.name) / 'lab')
        self.initial = self.versions.initialize()
        eligible = clusters(records(), self.config)
        snapshot = self.versions.snapshot()
        module = eligible[0]['modules'][0]
        p = snapshot / module
        text = p.read_text()
        old = next(line for line in text.splitlines() if line and text.count(line) == 1)
        candidate_patch = {'cluster_ids': [eligible[0]['cluster_id']],
            'changes': [{'module': module, 'before_sha256': digest(p.read_bytes()),
                         'old_text': old, 'new_text': old + '（合成机制测试）', 'reason': '机制测试原因'}],
            'applicability': ['仅机制测试'], 'counterexamples': ['艺术质量判断不在本测试范围'],
            'validation_cases': eligible[0]['case_ids']}
        self.vid = self.versions.propose(candidate_patch, eligible, self.config)
        self.candidate_info = self.versions.state()['versions'][self.vid]
        # scored内部模板来自真实FrozenWorkflow；这里只为覆盖回归门构造假分。
        inputs = frozen_cases() + [{**case(), 'case_id': cid} for cid in self.candidate_info['failed_ids']]
        self.parent = {}
        self.candidate = {}
        for c in inputs:
            original = scored(c)
            before, after = deepcopy(original), deepcopy(original)
            for review in before['reviews'].values(): review['scores'] = {d: 4.0 for d in DIMENSIONS}
            for review in after['reviews'].values(): review['scores'] = {d: 4.2 for d in DIMENSIONS}
            before['metrics'] = case_metrics(before['reviews'], before['hard_report']['passed'])
            after['metrics'] = case_metrics(after['reviews'], after['hard_report']['passed'])
            verify_case_record(before)
            verify_case_record(after)
            self.parent[c['case_id']] = before
            self.candidate[c['case_id']] = after
        self.expected = list(self.parent)
        self.gate = regression_gate(self.parent, self.candidate, self.expected,
                                    self.config, self.candidate_info['failed_ids'])
        self.assertTrue(self.gate['passed'], self.gate)
        self.active_manifest = file_manifest(self.versions.snapshot())

    def seal_report_with_log(self, text, count=107):
        folder = self.versions.root / 'regressions' / self.vid
        folder.mkdir(parents=True, exist_ok=True)
        log = folder / 'frozen_code_regression.txt'
        log.write_text(text)
        # passed与SHA均伪装为正确，实际日志必须单独被核验。
        decision = {**self.gate, 'code_tests': {'passed': True, 'test_count': count,
                                               'log_sha256': digest(log.read_bytes())}}
        report = {'version': self.vid, 'parent_version': self.candidate_info['parent'],
                  'content_hash': self.candidate_info['content_hash'], 'decision': decision,
                  'judge_policy_hash':judge_policy_hash(),'executor_identity':'SYNTHETIC_TEST_ONLY',
                  'parent': self.parent, 'candidate': self.candidate,
                  'expected_ids': self.expected, 'failed_ids': self.candidate_info['failed_ids']}
        path = folder / 'report.json'
        write(path, report)
        return decision, digest(path.read_bytes())

    def assert_log_rejected_without_merge(self, text, count=107):
        decision, evidence_hash = self.seal_report_with_log(text, count)
        with self.assertRaisesRegex(ValueError, '工程日志实际不是通过'):
            self.versions.decide(self.vid, decision, evidence_hash)
        state = self.versions.state()
        self.assertEqual(state['active'], self.initial['active'])
        self.assertEqual(state['versions'][self.vid]['status'], 'STAGED')
        self.assertEqual(file_manifest(self.versions.snapshot()), self.active_manifest)

    def test_real_report_sha_and_claimed_passed_cannot_hide_failed_log(self):
        self.assert_log_rejected_without_merge('Ran 107 tests in 0.2s\n\nFAILED (failures=1)\nOK\n')

    def test_real_report_sha_and_claimed_passed_cannot_replace_missing_ok(self):
        self.assert_log_rejected_without_merge('Ran 107 tests in 0.2s\n\nAll tests passed, trust me.\n')

    def test_ok_cannot_hide_wrong_test_count_or_error_trace(self):
        for text in ('Ran 1 test in 0.2s\n\nOK\n',
                     'ERROR: test_mechanism\nRan 107 tests in 0.2s\n\nOK\n'):
            with self.subTest(text=text):
                self.assert_log_rejected_without_merge(text)


if __name__ == '__main__':
    unittest.main()
