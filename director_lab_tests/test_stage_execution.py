"""执行层机制测试；所有评分均合成，不能作艺术基线。"""
from pathlib import Path
from copy import deepcopy
import tempfile
import unittest
from unittest.mock import patch
from director_lab.common import ROOT,read,write,digest,JUDGES
from director_lab.workflow import FrozenWorkflow,error_kind,STAGES,CoreValidationError,QualityRejected
from director_lab.executor import ExecutionTimeout,OutputSchemaError,ProcessExecutionError,IsolatedExecutor
from director_lab.loop import DirectorLab
from director_lab_tests.test_workflow_and_human import case,SyntheticActor,scored

class StageExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.lab=DirectorLab(self.root/'lab',executor_identity='SYNTHETIC_TEST_ONLY');self.lab.initialize();self.c=case();self.folder=self.root/'run'
    def flow(self,actor):return FrozenWorkflow(self.lab.versions.snapshot(),self.folder,actor,self.lab.config,'SYNTHETIC_TEST_ONLY')
    def test_four_failure_classes_have_distinct_meanings(self):
        for err,kind in [(ExecutionTimeout('test'),'INFRA_TIMEOUT'),(OutputSchemaError('test'),'MODEL_ERROR'),(ProcessExecutionError(1,'usage_limit'),'MODEL_ERROR'),(ValueError('test'),'HARNESS_ERROR'),(QualityRejected('test'),'QUALITY_FAIL')]:self.assertEqual(error_kind(err),kind)
    def test_timeout_three_attempts_then_infra_fail_and_resume_never_resets_budget(self):
        class Actor(SyntheticActor):
            def __init__(self):super().__init__();self.plan_calls=0
            def call(self,role,payload,instruction,schema):
                if role=='director_under_test' and '只设计当前段' in payload.get('task',''):
                    self.plan_calls+=1;raise ExecutionTimeout('合成超时')
                return super().call(role,payload,instruction,schema)
        actor=Actor();r=self.flow(actor).run_case(self.c);self.assertEqual(r['status'],'INFRA_FAIL');self.assertEqual(r['outcome'],'INFRA_TIMEOUT');self.assertIsNone(r['metrics']);self.assertEqual(actor.plan_calls,3)
        self.assertEqual(r['retry_counts']['DIRECTOR_PLAN:S01:0'],2)
        doc=read(self.folder/'runtime'/('lab_'+self.c['case_id']+'.json'));before=[h['action'] for h in doc['history']]
        r2=self.flow(actor).run_case(self.c);self.assertEqual(r2['status'],'INFRA_FAIL');self.assertEqual(actor.plan_calls,3)
        after=[h['action'] for h in read(self.folder/'runtime'/('lab_'+self.c['case_id']+'.json'))['history']];self.assertEqual(before,after)
    def test_one_transient_timeout_recovers_without_redoing_earlier_stages(self):
        class Actor(SyntheticActor):
            def __init__(self):super().__init__();self.first=True
            def call(self,role,payload,instruction,schema):
                if role=='director_under_test' and '只设计当前段' in payload.get('task','') and self.first:self.first=False;raise ExecutionTimeout('合成瞬时超时')
                return super().call(role,payload,instruction,schema)
        a=Actor();r=self.flow(a).run_case(self.c);self.assertEqual(r['status'],'COMPLETE',r.get('error'))
        self.assertEqual(sum('只做完整剧本理解' in p.get('task','') for _,p in a.calls),1);self.assertEqual(sum('仅按戏剧Beat' in p.get('task','') for _,p in a.calls),1)
        self.assertEqual(r['retry_counts']['DIRECTOR_PLAN:S01:0'],1);self.assertTrue(set(STAGES)<=set(r['stage_timings']))
    def test_host_interruption_resumes_from_director_plan_checkpoint(self):
        class Actor(SyntheticActor):
            def call(self,role,payload,instruction,schema):
                if role=='director_under_test' and '只设计当前段' in payload.get('task',''):raise KeyboardInterrupt()
                return super().call(role,payload,instruction,schema)
        with self.assertRaises(KeyboardInterrupt):self.flow(Actor()).run_case(self.c)
        a=SyntheticActor();r=self.flow(a).run_case(self.c);self.assertEqual(r['status'],'COMPLETE',r.get('error'))
        self.assertFalse(any('只做完整剧本理解' in p.get('task','') or '仅按戏剧Beat' in p.get('task','') for _,p in a.calls))
        for stage in ('SCRIPT_ANALYSIS','ASSET_GATE','SEGMENTATION'):self.assertTrue(r['stage_timings'][stage]['checkpoint_reused'])
    def test_completed_judges_not_recalled_when_other_judge_fails(self):
        class Actor(SyntheticActor):
            def call(self,role,payload,instruction,schema):
                if role=='human_feel_judge':raise ExecutionTimeout('合成评审超时')
                return super().call(role,payload,instruction,schema)
        r=self.flow(Actor()).run_case(self.c);self.assertEqual(r['status'],'INFRA_FAIL');self.assertEqual(len(r['reviews']),2)
        a=SyntheticActor();r=self.flow(a).run_case(self.c);self.assertEqual(r['status'],'INFRA_FAIL');self.assertEqual(a.calls,[])
    def test_context_preserves_all_quality_modules_and_excludes_judge_or_framework(self):
        a=SyntheticActor();r=self.flow(a).run_case(self.c);self.assertEqual(r['status'],'COMPLETE',r.get('error'))
        p=next(p for role,p in a.calls if '只设计当前段' in p.get('task',''))
        for prefix in ('04_','05_','06_','07_','09_'):self.assertTrue(any(Path(f).name.startswith(prefix) for f in p['frozen_director_materials']))
        self.assertFalse(any(Path(f).name.startswith('08_') for f in p['frozen_director_materials']));self.assertNotIn('scorecard',p);self.assertNotIn('reviews',p);self.assertNotIn('history',p)
        import ast
        source=(self.lab.versions.snapshot()/'agent_core/validators.py').read_text()
        expected='\n\n'.join(ast.get_source_segment(source,n) for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name in ('flatten','validate_continuity'))
        self.assertEqual(p['frozen_director_materials']['agent_core/validators.py::flatten,validate_continuity'],expected)
        source=(self.lab.versions.snapshot()/'agent_core/qc.py').read_text()
        expected=next(ast.get_source_segment(source,n) for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='validate_plan')
        self.assertEqual(p['frozen_director_materials']['agent_core/qc.py::validate_plan'],expected)

    def test_judge_receives_existing_evidence_reference_contract(self):
        a=SyntheticActor();r=self.flow(a).run_case(self.c);self.assertEqual(r['status'],'COMPLETE',r.get('error'))
        p=next(p for role,p in a.calls if role in JUDGES)
        # 只约束 JSONPointer 必须指向方案正文，不能向 Director 泄露 Judge 资料。
        self.assertIn('judge_output_contract',p)
        self.assertIn('/segments/<序号>/director_plan/performance',p['judge_output_contract'])
        self.assertIn('不改变你的独立评分标准',p['judge_output_contract'])
    def test_skill_engineer_is_locked_even_with_baseline_or_failure_evidence(self):
        self.assertEqual(self.lab.optimize_once()['status'],'SKILL_ENGINEER_LOCKED')
    def test_self_correction_sees_its_rejected_current_plan_without_silent_rewrite(self):
        class Actor(SyntheticActor):
            def __init__(self):super().__init__();self.first=True
            def call(self,role,payload,instruction,schema):
                response=super().call(role,payload,instruction,schema)
                if role=='director_under_test' and '只设计当前段' in payload.get('task','') and self.first:
                    self.first=False;response['dramatic_goal']='故意违反原字段合同'
                return response
        a=Actor();r=self.flow(a).run_case(self.c);self.assertEqual(r['status'],'COMPLETE',r.get('error'))
        correction=next(p for _,p in a.calls if 'own_validation_error' in p)
        self.assertEqual(correction['rejected_current_plan']['dramatic_goal'],'故意违反原字段合同')
        self.assertNotIn('scorecard',correction);self.assertNotIn('reviews',correction)
        raw=read(self.folder/'stage_outputs'/self.c['case_id']/'DIRECTOR_PLAN_S01_0.json')
        self.assertEqual(raw['dramatic_goal'],'故意违反原字段合同');self.assertEqual(r['infra_failure_counts'],{})
    def test_repeated_invalid_business_output_is_model_error_not_artistic_failure(self):
        class Actor(SyntheticActor):
            def call(self,role,payload,instruction,schema):
                response=super().call(role,payload,instruction,schema)
                if role=='director_under_test' and '只设计当前段' in payload.get('task',''):response['dramatic_goal']='无效的锁定字段'
                return response
        a=Actor();r=self.flow(a).run_case(self.c)
        self.assertEqual(r['outcome'],'MODEL_ERROR');self.assertEqual(r['failed_stage'],'DIRECTOR_PLAN');self.assertIsNone(r['metrics'])
        self.assertEqual(sum('只设计当前段' in p.get('task','') for _,p in a.calls),3)
        b=SyntheticActor();r=self.flow(b).run_case(self.c);self.assertEqual(r['outcome'],'MODEL_ERROR');self.assertEqual(b.calls,[])
    def test_valid_plan_qc_rejection_is_quality_fail_after_model_contract_was_fixed(self):
        class Actor(SyntheticActor):
            def __init__(self):super().__init__();self.first=True
            def call(self,role,payload,instruction,schema):
                response=super().call(role,payload,instruction,schema)
                if role=='director_under_test' and '只设计当前段' in payload.get('task',''):
                    if self.first:self.first=False;response['dramatic_goal']='第一次无效合同'
                    else:next(iter(response['qc_review']['checks'].values()))['passed']=False
                return response
        r=self.flow(Actor()).run_case(self.c);self.assertEqual(r['outcome'],'QUALITY_FAIL');self.assertEqual(r['failed_stage'],'QC');self.assertIsNone(r['metrics'])
    def test_pending_question_is_revised_by_model_and_not_removed_by_harness(self):
        class Actor(SyntheticActor):
            def __init__(self):super().__init__();self.first=True
            def call(self,role,payload,instruction,schema):
                response=super().call(role,payload,instruction,schema)
                if role=='director_under_test' and '只设计当前段' in payload.get('task','') and self.first:
                    self.first=False;response['user_decisions']=['请确认本稿']
                return response
        a=Actor();r=self.flow(a).run_case(self.c);self.assertEqual(r['status'],'COMPLETE',r.get('error'))
        raw=read(self.folder/'stage_outputs'/self.c['case_id']/'DIRECTOR_PLAN_S01_0.json');self.assertEqual(raw['user_decisions'],['请确认本稿'])
        self.assertEqual(r['runtime_document']['segments'][0]['plan_revision'],2)
        receipts=list((self.folder/'synthetic_receipts'/self.c['case_id']).glob('S01.*.json'));self.assertEqual(len(receipts),1);self.assertEqual(receipts[0].name,'S01.v2.json')
    def test_maximum_retries_cannot_be_configured_above_two(self):
        e=read(ROOT/'execution_config.json');e['infra_retries_max']=3
        with self.assertRaises(ValueError):FrozenWorkflow(self.lab.versions.snapshot(),self.folder,SyntheticActor(),self.lab.config,'SYNTHETIC_TEST_ONLY',e)

class StageProcessLogTests(unittest.TestCase):
    def test_stage_timeout_saves_logs_and_does_not_mutate_shared_executor(self):
        from director_lab_tests.test_executor import executor,MAC,SCHEMA
        if not MAC:self.skipTest('需macOS真实隔离进程')
        with tempfile.TemporaryDirectory() as tmp:
            actor=executor("import sys,time;print('started',flush=True);sys.stderr.write('Bearer abcdefghijklmnop\\n');sys.stderr.flush();time.sleep(3)",timeout_sec=10,audit_dir=Path(tmp)/'calls')
            with self.assertRaises(ExecutionTimeout):actor.call_stage('director',{},'test',SCHEMA,stage='DIRECTOR_PLAN',timeout_sec=.5)
            self.assertEqual(actor.timeout_sec,10)
            folder=next((Path(tmp)/'calls').iterdir());meta=read(folder/'metadata.json');process=read(folder/'process.json')
            self.assertEqual(meta['stage'],'DIRECTOR_PLAN');self.assertEqual(process['timeout_sec'],.5)
            self.assertGreater(process['duration_sec'],.45);self.assertIn('started',(folder/'stdout.jsonl').read_text())
            self.assertNotIn('abcdefghijklmnop',(folder/'stderr.txt').read_text());self.assertIn('[REDACTED]',(folder/'stderr.txt').read_text())
            self.assertEqual((folder/'stderr.txt').stat().st_mode & 0o777,0o600)

class BaselineDenominatorTests(unittest.TestCase):
    def test_one_infra_failure_leaves_denominator_fifteen_and_no_overall_art_average(self):
        from director_lab.baseline import BaselineRound,PersistentBudget
        from director_lab.datasets import frozen_cases
        with tempfile.TemporaryDirectory() as tmp:
            lab=DirectorLab(tmp,executor_identity='SYNTHETIC_TEST_ONLY');lab.initialize();runner=BaselineRound(lab)
            inputs=frozen_cases()+[{**case(),'origin':phase} for phase in ('EXPLORATION',)*5+('ADVERSARIAL',)*5]
            write(runner.folder/'inputs.json',inputs);runner.state={'judge_policy_hash':__import__('director_lab.contracts',fromlist=['judge_policy_hash']).judge_policy_hash(),'generation_failures':[],'version':'v1_0_engineered'};runner.budget=PersistentBudget(None,240,runner.folder/'budget.json')
            results={c['case_id']:scored(c) for c in inputs};c=inputs[-1];results[c['case_id']]={'case':c,'status':'INFRA_FAIL','outcome':'INFRA_TIMEOUT','failed_stage':'DIRECTOR_PLAN','metrics':None,'reviews':{},'retry_counts':{'DIRECTOR_PLAN':2}}
            r=runner._report(results);self.assertEqual(r['expected_total'],15);self.assertEqual(r['valid_scored_count'],14);self.assertEqual(r['infra_fail_count'],1);self.assertIsNone(r['art_summary']);self.assertFalse(r['baseline_complete'])

if __name__=='__main__':unittest.main()
