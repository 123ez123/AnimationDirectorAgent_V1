from contextlib import redirect_stdout,redirect_stderr
import io
import json
from pathlib import Path
import tempfile
import unittest
from jsonschema import Draft202012Validator
from quality_eval.__main__ import main
from quality_eval.freeze import ROOT
from quality_eval.reporting import refresh
from quality_eval.review import rubric
from quality_eval.session import EvaluationSession
from quality_tests.support import staged


class TestSourcesAndCLI(unittest.TestCase):
    def invoke(self,root,*args):
        out,err=io.StringIO(),io.StringIO()
        with redirect_stdout(out),redirect_stderr(err):code=main(['--runs',root,*args])
        return code,out.getvalue(),err.getvalue()
    def test_quality_schema_definitions_valid(self):
        for path in (ROOT/'quality_eval/schemas').glob('*.json'):
            Draft202012Validator.check_schema(json.loads(path.read_text()))
    def test_rubric_contains_all_15_items_without_quotas_and_source_files_exist(self):
        items=rubric()['items'];self.assertEqual(len(items),15)
        self.assertEqual({i['id'] for i in items},{f'Q{i:02}' for i in range(1,16)})
        self.assertTrue(all(i['quota'] is None for i in items))
        for item in items:
            for source in item['sources']:self.assertTrue((ROOT/source).is_file())
    def test_cli_prepare_stops_and_generate_denied(self):
        with tempfile.TemporaryDirectory() as root:
            code,out,err=self.invoke(root,'prepare','quiet');self.assertEqual(code,0,err);self.assertIn('PROJECT_ASSET_DECISION',out)
            code,out,err=self.invoke(root,'generate','quiet');self.assertEqual(code,2);self.assertEqual(out,'')
    def test_summary_does_not_count_synthetic_workflow_as_real(self):
        with tempfile.TemporaryDirectory() as root:
            session=staged(root);session.approve_current('comedy','确认',1,'合成测试',origin='SYNTHETIC_TEST');session.generate_current('comedy')
            summary=refresh(session)
            self.assertEqual(summary['cases'],[]);self.assertEqual(summary['real_human_approvals'],0);self.assertEqual(summary['traditional_animation_quality_claim'],'UNPROVEN')
    def test_actual_unreviewed_candidate_cannot_be_counted_complete(self):
        with tempfile.TemporaryDirectory() as root:
            session=EvaluationSession(root);session.prepare('quiet');result=refresh(session)
            self.assertEqual(result['completed_case_count'],0)
            self.assertIn('阿遥',result['cases'][0]['pending_asset_ids'])
            self.assertEqual(result['cases'][0]['completed_current_human_review_count'],0)
