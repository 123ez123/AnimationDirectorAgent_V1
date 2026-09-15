import json
from pathlib import Path
import tempfile
import unittest
from quality_eval.analyzer import analyze
from quality_eval.case_director import first_plan
from quality_eval.controls import ablate
from quality_eval.session import EvaluationSession
from quality_tests.support import staged


class TestCases(unittest.TestCase):
    def test_five_cases_current_segments_run_real_runtime_with_synthetic_user_input(self):
        for case in ['dialogue','comedy','emotion','danger','quiet']:
            with self.subTest(case=case),tempfile.TemporaryDirectory() as root:
                session=staged(root,case)
                self.assertEqual(session.ledger(case)['state'],'WAIT_USER_APPROVAL')
                self.assertFalse(session.ledger(case)['case_workflow_complete'])
                with self.assertRaises(ValueError):session.generate_current(case)
                with self.assertRaises(ValueError):session.approve_current(case,'不可以',1,'合成测试',origin='SYNTHETIC_TEST')
                session.approve_current(case,'确认',1,'合成测试，非真实用户审批',origin='SYNTHETIC_TEST')
                text=session.generate_current(case)
                for item in ['BGM=FORBIDDEN','禁止背景音乐','禁止配乐','[引用资产]','[动画 Timing]']:
                    self.assertIn(item,text)
                ledger=session.ledger(case)
                self.assertTrue(ledger['segments'][0]['workflow_complete'])
                self.assertEqual(ledger['human_quality_verdict'],'UNREVIEWED')
                self.assertFalse(ledger['real_video_evaluated'])
                self.assertEqual(ledger['run_origin'],'SYNTHETIC_TEST')
                self.assertEqual(ledger['case_workflow_complete'],case!='dialogue')

    def test_long_dialogue_has_8_beats_without_future_detailed_plans(self):
        with tempfile.TemporaryDirectory() as root:
            session=staged(root,'dialogue');doc=session.store.load('eval_dialogue')
            self.assertEqual(len(doc['segments']),8)
            self.assertEqual(sum(s['estimated_duration_sec'] for s in doc['segments']),196)
            self.assertTrue(all(s['director_plan'] is None and s['approval'] is None for s in doc['segments'][1:]))
            session.approve_current('dialogue','确认',1,'合成测试',origin='SYNTHETIC_TEST');session.generate_current('dialogue')
            session.runtime('dialogue').next_segment()
            self.assertEqual(session.runtime('dialogue').check_segment_assets(),[])
            self.assertFalse(session.ledger('dialogue')['case_workflow_complete'])
            with self.assertRaises(ValueError):session.stage_first_plan('dialogue')

    def test_real_candidate_stops_at_project_asset_decision(self):
        with tempfile.TemporaryDirectory() as root:
            session=EvaluationSession(root);state=session.prepare('quiet')
            self.assertEqual(state['state'],'PROJECT_ASSET_DECISION')
            self.assertEqual(session.store.load('eval_quiet')['segments'],[])
            with self.assertRaises(ValueError):session.stage_first_plan('quiet')
            with self.assertRaises(ValueError):session.decide_missing('quiet',['阿遥'],'确认没有','伪造合成决定',origin='SYNTHETIC_TEST')

    def test_real_candidate_rejects_synthetic_approval(self):
        with tempfile.TemporaryDirectory() as root:
            session=EvaluationSession(root);session.prepare('quiet')
            assets=[a['asset_id'] for a in session.store.load('eval_quiet')['assets']['assets']]
            session.decide_missing('quiet',assets,'确认没有','本测试用来模拟真实入口的明确输入',origin='HUMAN')
            session.after_asset_decisions('quiet');session.stage_first_plan('quiet')
            with self.assertRaises(ValueError):session.approve_current('quiet','确认',1,'合成替用户确认',origin='SYNTHETIC_TEST')

    def test_quiet_no_pov_or_dutch_quota(self):
        with tempfile.TemporaryDirectory() as root:
            session=staged(root,'quiet');doc=session.store.load('eval_quiet')
            self.assertEqual(len(doc['segments'][0]['director_plan']['shots']),1)
            report=analyze(doc)
            self.assertIsNone(report['quality_score'])
            self.assertFalse(any(r['criterion_id'] in {'Q08','Q09','Q10','Q13'} for r in report['risks']))

    def test_danger_pov_has_eye_position_and_information_constraints(self):
        with tempfile.TemporaryDirectory() as root:
            session=staged(root,'danger');plan=session.store.load('eval_danger')['segments'][0]['director_plan']
            pov=plan['shots'][1]
            self.assertEqual(pov['subjectivity'],'subjective')
            self.assertIn('阿岚眼位',pov['camera']);self.assertIn('不得出现她的脸',pov['camera'])
            self.assertIn('左前臂',pov['foreground']);self.assertIn('失衡',plan['shots'][2]['motivation'])

    def test_synchronous_control_flag_is_risk_not_artistic_score(self):
        with tempfile.TemporaryDirectory() as root:
            session=staged(root);control=ablate(session.store.load('eval_comedy'),'synchronous_reaction')
            report=analyze(control['document'])
            self.assertTrue(any(r['criterion_id']=='Q04' for r in report['risks']))
            self.assertIsNone(report['quality_score']);self.assertEqual(control['origin'],'SYNTHETIC_ABLATION')

    def test_average_safe_camera_control_flags_two_risks(self):
        with tempfile.TemporaryDirectory() as root:
            session=staged(root);control=ablate(session.store.load('eval_comedy'),'average_safe_camera')
            report=analyze(control['document'])
            self.assertTrue({'Q10','Q13'}<={r['criterion_id'] for r in report['risks']})

    def test_emotion_label_control_flag(self):
        with tempfile.TemporaryDirectory() as root:
            session=staged(root);control=ablate(session.store.load('eval_comedy'),'emotion_label')
            self.assertTrue(any(r['criterion_id']=='Q02' for r in analyze(control['document'])['risks']))

    def test_unmotivated_angle_and_wrong_continuity_fail_core_qc(self):
        for kind in ['unmotivated_dutch','wrong_continuity']:
            with tempfile.TemporaryDirectory() as root:
                session=staged(root);control=ablate(session.store.load('eval_comedy'),kind)
                self.assertFalse(analyze(control['document'])['core_qc']['passed'])

    def test_automatic_diagnostics_do_not_modify_original_plan(self):
        with tempfile.TemporaryDirectory() as root:
            session=staged(root);before=session.store.load('eval_comedy')
            analyze(before);self.assertEqual(session.store.load('eval_comedy'),before)
    def test_precompiled_plan_cannot_pretend_to_understand_provided_images(self):
        from copy import deepcopy
        with tempfile.TemporaryDirectory() as root:
            session=staged(root,'quiet');doc=session.store.load('eval_quiet');doc['state']['state']='DIRECTOR_PLAN'
            doc['assets']['assets'][0]['status']='AVAILABLE'
            with self.assertRaises(ValueError):first_plan(doc,session.case('quiet'))
