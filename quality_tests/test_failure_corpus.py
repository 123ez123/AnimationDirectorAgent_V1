from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from quality_eval.failure_corpus import FailureCorpus
from quality_tests.support import staged


class TestCorpus(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.session=staged(self.tmp.name);self.doc=self.session.store.load('eval_comedy');self.corpus=self.session.corpus
    def report(self,kind='SYNTHETIC_TEST'):
        return self.corpus.report(self.doc,'comedy',['Q04'],'合成测试反馈：两人的反应还需要错开。','测试审核者',kind=kind,feedback_ref='synthetic-local-test')
    def test_empty_actual_corpus_stays_empty(self):self.assertEqual(self.corpus.list_real(),[])
    def test_synthetic_failures_are_not_real_feedback(self):
        self.report();self.assertEqual(self.corpus.list_real(),[])
    def test_snapshot_contains_input_original_plan_and_module_mapping(self):
        fid=self.report();record=self.corpus.summary(fid)['record']
        self.assertEqual(record['input_scene'],self.doc['segments'][0]['script_span'])
        self.assertEqual(record['original_plan'],self.doc['segments'][0]['director_plan'])
        self.assertEqual(record['corresponding_modules'],['modules/04_PERFORMANCE_DIRECTING.md'])
        self.assertIsNone(record['revised_plan']);self.assertEqual(record['needs_general_rule'],'UNDECIDED')
    def test_manual_change_and_revised_plan_append_without_losing_original(self):
        fid=self.report();before=self.corpus.summary(fid)['record']['original_plan']
        self.corpus.manual_change(fid,'小芽转眼再晚0.2秒，耳朵先动保持。','测试审核者',kind='SYNTHETIC_TEST',needs_general_rule='YES')
        p=deepcopy(before);p['qc_passed']=False;p['performance']['小芽']['reaction_delay_sec']+=.2
        self.session.submit_plan('comedy',p,user_change='小芽转眼晚0.2秒');self.session.qc('comedy')
        self.corpus.attach_revision(fid,self.session.store.load('eval_comedy'),'测试审核者',kind='SYNTHETIC_TEST')
        result=self.corpus.summary(fid)
        self.assertEqual(result['record']['original_plan'],before);self.assertNotEqual(result['record']['revised_plan'],before)
        self.assertEqual(result['event_count'],3);self.assertTrue(result['record']['confirmation_required'])
        with self.assertRaises(ValueError):self.session.generate_current('comedy')
    def test_same_plan_cannot_be_attached_as_revision(self):
        fid=self.report();self.corpus.manual_change(fid,'先评审','测试',kind='SYNTHETIC_TEST')
        with self.assertRaises(ValueError):self.corpus.attach_revision(fid,self.doc,'测试',kind='SYNTHETIC_TEST')
    def test_only_qc_metadata_change_not_substantive_revision(self):
        fid=self.report();self.corpus.manual_change(fid,'只改审核文字是不够的','测试',kind='SYNTHETIC_TEST')
        p=deepcopy(self.doc['segments'][0]['director_plan']);p['qc_passed']=False;p['qc_review']['reviewer']='换一个审核名字'
        self.session.submit_plan('comedy',p,user_change='只换审核记录');self.session.qc('comedy')
        with self.assertRaises(ValueError):self.corpus.attach_revision(fid,self.session.store.load('eval_comedy'),'测试',kind='SYNTHETIC_TEST')
    def test_cannot_turn_synthetic_origin_into_real_failure(self):
        fid=self.report()
        with self.assertRaises(ValueError):self.corpus.manual_change(fid,'改反应差','真实人工',kind='HUMAN')
    def test_event_tampering_detected(self):
        fid=self.report();path=self.corpus._path(fid)
        event=json.loads(path.read_text());event['payload']['human_feedback']='被改过'
        path.write_text(json.dumps(event)+'\n')
        with self.assertRaises(ValueError):self.corpus.events(fid)
    def test_truncating_complete_last_event_detected(self):
        fid=self.report();self.corpus.manual_change(fid,'改反应差','测试',kind='SYNTHETIC_TEST')
        path=self.corpus._path(fid);path.write_text(path.read_text().splitlines()[0]+'\n')
        with self.assertRaises(ValueError):self.corpus.events(fid)
    def candidate(self,fid):
        return {'candidate_id':'reaction_candidate','failure_ids':[fid],'hypothesis':'共享刺激时按信息接收顺序分层反应，而非绑定一个全体开关。','applicable_conditions':'多人同时能接收到同一声音/事件；不是要求所有人反应。','counterexamples':['安静独处，不需要多人反应差；未听见事件的人可以不反应。'],'target_modules':['modules/04_PERFORMANCE_DIRECTING.md'],'validation_case_ids':['dialogue','comedy','danger','quiet'],'status':'PROPOSED','promotion_decision':None,'core_rule_modified':False}
    def test_candidate_does_not_install_or_change_core_rule(self):
        fid=self.report();self.corpus.manual_change(fid,'把此问题作为研究候选','测试',kind='SYNTHETIC_TEST',needs_general_rule='YES')
        path=self.corpus.propose_rule(self.candidate(fid),'测试',kind='SYNTHETIC_TEST')
        candidate=json.loads(path.read_text());self.assertEqual(candidate['status'],'PROPOSED');self.assertFalse(candidate['core_rule_modified'])
    def test_undecided_failure_cannot_auto_promote(self):
        fid=self.report()
        with self.assertRaises(ValueError):self.corpus.propose_rule(self.candidate(fid),'测试',kind='SYNTHETIC_TEST')
    def test_camera_quota_candidate_rejected(self):
        fid=self.report();self.corpus.manual_change(fid,'研究问题','测试',kind='SYNTHETIC_TEST',needs_general_rule='YES')
        candidate=self.candidate(fid);candidate['hypothesis']='每段必须至少有一个 POV。'
        with self.assertRaises(ValueError):self.corpus.propose_rule(candidate,'测试',kind='SYNTHETIC_TEST')
    def test_unsafe_failure_id_rejected(self):
        with self.assertRaises(ValueError):self.corpus.events('../escape')
    def test_rule_validation_cannot_use_synthetic_workflow_as_real_quality_evidence(self):
        from quality_tests.support import filled_review
        from quality_eval.rule_iteration import record_validation
        fid=self.report();self.corpus.manual_change(fid,'研究反应差','测试',kind='SYNTHETIC_TEST',needs_general_rule='YES')
        self.corpus.propose_rule(self.candidate(fid),'测试',kind='SYNTHETIC_TEST')
        review=filled_review(self.doc);path=self.session.reviews.save(review,self.doc)
        with self.assertRaises(ValueError):record_validation(self.session,'reaction_candidate',[path],'测试','安静戏无需多人反应。')
