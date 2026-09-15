"""拆段自修正只接原硬错误；全部模型回答为机制夹具。"""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from director_lab.common import ROOT,read
from director_lab.loop import DirectorLab
from director_lab.workflow import FrozenWorkflow,BudgetExecutor
from director_lab_tests.test_workflow_and_human import SyntheticActor,case

class MappingRetryTests(unittest.TestCase):
    def test_rejected_paraphrase_returns_only_own_error_and_preserves_full_script(self):
        class Actor(SyntheticActor):
            def __init__(self):super().__init__();self.maps=0
            def call(self,role,payload,instruction,schema):
                result=super().call(role,payload,instruction,schema)
                if role=='director_under_test' and '仅按戏剧Beat' in payload.get('task',''):
                    self.maps+=1
                    if self.maps==1:result['mapping'][0]['start_content']='概述代替原文，不能接受'
                return result
        with tempfile.TemporaryDirectory() as tmp:
            lab=DirectorLab(Path(tmp)/'lab',executor_identity='SYNTHETIC_TEST_ONLY');lab.initialize();actor=Actor()
            c=case();r=FrozenWorkflow(lab.versions.snapshot(),Path(tmp)/'run',actor,read(ROOT/'config.json'),'SYNTHETIC_TEST_ONLY').run_case(c)
            self.assertEqual(r['status'],'COMPLETE',r.get('error'));self.assertEqual(actor.maps,2)
            retry=next(p for role,p in actor.calls if 'rejected_mapping' in p)
            self.assertIn('不得凭空增加剧情',retry['own_validation_error']);self.assertNotIn('scorecard',retry);self.assertNotIn('reviews',retry)
            self.assertEqual(r['director_packet']['script'],c['script'])
    def test_repeated_invalid_mapping_is_bounded_without_approval(self):
        class Actor(SyntheticActor):
            def call(self,role,payload,instruction,schema):
                result=super().call(role,payload,instruction,schema)
                if role=='director_under_test' and '仅按戏剧Beat' in payload.get('task',''):result['mapping'][0]['start_content']='不在剧本'
                return result
        with tempfile.TemporaryDirectory() as tmp:
            lab=DirectorLab(Path(tmp)/'lab',executor_identity='SYNTHETIC_TEST_ONLY');lab.initialize();actor=Actor();c=case()
            r=FrozenWorkflow(lab.versions.snapshot(),Path(tmp)/'run',actor,read(ROOT/'config.json'),'SYNTHETIC_TEST_ONLY').run_case(c)
            self.assertEqual(r['status'],'ERROR');self.assertIsNone(r['metrics'])
            maps=[p for role,p in actor.calls if '仅按戏剧Beat' in p.get('task','')];self.assertEqual(len(maps),3)
            d=read(Path(tmp)/'run/runtime'/('lab_'+c['case_id']+'.json'));self.assertFalse(any(h['action']=='approve' for h in d['history']))

class HardContentReferenceTests(unittest.TestCase):
    def test_hard_pass_cannot_reference_only_metadata_or_story(self):
        from director_lab_tests.test_gates_and_contracts import packet_fixture,judgment_fixture
        from director_lab.contracts import validate_judgment
        for ref in ['/script','/segments/0/duration_sec','/segments']:
            r=judgment_fixture();r['hard_evidence'][0]['refs']=[ref]
            with self.subTest(ref=ref),self.assertRaises(ValueError):validate_judgment(r,packet_fixture())
    def test_failure_for_learning_cannot_reference_metadata(self):
        from director_lab_tests.test_gates_and_contracts import packet_fixture,judgment_fixture
        from director_lab.contracts import validate_judgment
        r=judgment_fixture();r['failures']=[{'type':'idle_listener','cause_code':'listener_goal_not_carried_into_body','modules':['modules/04_PERFORMANCE_DIRECTING.md'],'refs':['/segments/0/duration_sec'],'cause':'合成因果声明缺实际方案证据'}]
        with self.assertRaises(ValueError):validate_judgment(r,packet_fixture())
