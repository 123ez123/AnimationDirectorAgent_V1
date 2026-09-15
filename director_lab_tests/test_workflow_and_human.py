"""只在临时目录模拟模型与人工；没有真实导演质量分或生产确认。"""
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from uuid import uuid4
import tempfile
import unittest
from unittest.mock import patch
from director_lab.common import ROOT,DIMENSIONS,JUDGES,read,write,digest
from director_lab.contracts import SEMANTIC_HARD,verify_case_record,clean_packet,judge_policy_hash
from director_lab.hard_rules import hard_evidence
from director_lab.datasets import frozen_cases,NoveltyIndex
from director_lab.workflow import FrozenWorkflow,BudgetExecutor,public_scorecard
from director_lab.loop import DirectorLab
from director_lab.gates import case_metrics,release_gate
from tests import support

CONFIG=read(ROOT/'config.json')

def case():return {'case_id':'mechanism_'+uuid4().hex[:12],'title':'仅机制夹具','script':support.SCRIPT,'profile':30,'category':'强情绪人物戏','origin':'SYNTHETIC_TEST_ONLY','assets_policy':'NO_EXTERNAL_ASSETS_SYNTHETIC','human_gold_status':'UNREVIEWED'}

def fake_judgment(packet):
    p='/segments/0/director_plan/'
    name=next(iter(packet['segments'][0]['director_plan']['performance']))
    refs={'performance':p+'performance/'+name+'/action_chain','expression_subtext':p+'performance/'+name+'/expression_change','cinematography':p+'shots/0/composition','timing':p+'timing/0','human_feel':p+'performance/'+name+'/silent_reaction','continuity':p+'continuity/end/axis'}
    return {'verdict':'PASS','scores':{d:4.5 for d in DIMENSIONS},'ai_smell':0,'evidence':[{'dimension':d,'refs':[refs[d]],'reason':'合成机制夹具，不是实际艺术判断。'} for d in DIMENSIONS],'failures':[],'hard_checks':{h:'PASS' for h in SEMANTIC_HARD},'hard_evidence':[{'check':h,'refs':[refs['cinematography']],'reason':'只检验格式与门，不是实际语义判断。'} for h in SEMANTIC_HARD]}

class SyntheticActor:
    def __init__(self,bad_judge=False,invalid_plan=False):self.calls=[];self.bad_judge=bad_judge;self.invalid_plan=invalid_plan
    def call(self,role,payload,instruction,schema):
        self.calls.append((role,deepcopy(payload)))
        if role=='director_under_test':
            if '只做完整剧本理解' in payload['task']:return {'understanding':support.understanding(),'assets':support.manifest()}
            if '仅按戏剧Beat' in payload['task']:return {'mapping':support.mapping(count=2)}
            if self.invalid_plan:return {'segment_id':'INVALID'}
            return support.plan(payload['current_segment'],payload['previous_end'])
        r=fake_judgment(payload['director_packet'])
        if self.bad_judge and role=='human_feel_judge':r['evidence']=[]
        return r

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.lab=DirectorLab(self.root/'lab',executor_identity='SYNTHETIC_TEST_ONLY');self.lab.initialize()
    def tearDown(self):self.temp.cleanup()
    def workflow(self,actor):return FrozenWorkflow(self.lab.versions.snapshot(),self.root/'run',actor,CONFIG,'SYNTHETIC_TEST_ONLY')
    def test_full_two_segments_use_actual_frozen_state_machine(self):
        actor=SyntheticActor();c=case();r=self.workflow(actor).run_case(c)
        self.assertEqual(r['status'],'COMPLETE',r.get('error'));self.assertEqual(len(r['director_packet']['segments']),2)
        core=read(self.root/'run/runtime'/('lab_'+c['case_id']+'.json'))
        self.assertEqual(core['state']['state'],'PROJECT_COMPLETE')
        actions=[e['action'] for e in core['history']]
        self.assertLess(actions.index('request_assets'),actions.index('map_segments'))
        self.assertEqual(actions.count('check_segment_assets'),2)
        self.assertEqual(actions.count('approve'),2)
        self.assertEqual(actions.count('generate_prompt'),2)
        self.assertEqual(r['workflow_mode'],'SYNTHETIC_BENCHMARK_ONLY')
        self.assertFalse(r['hard_report']['production_confirmation_used'])
        self.assertFalse(list((self.root/'run').rglob('seedance_prompt.json')))
        verify_case_record(r)
    def test_materials_separated_and_judges_never_see_initial_reviews(self):
        actor=SyntheticActor();r=self.workflow(actor).run_case(case());self.assertEqual(r['status'],'COMPLETE',r.get('error'))
        calls=actor.calls
        for role,p in calls:
            if role=='director_under_test':
                self.assertNotIn('scorecard',p);self.assertNotIn('failure_taxonomy',p);self.assertNotIn('judge_reviews',p)
                if '只设计当前段' in p.get('task',''):
                    for prefix in ('04_','05_','06_','07_','09_'):
                        self.assertTrue(any(Path(x).name.startswith(prefix) for x in p['frozen_director_materials']))
                    self.assertFalse(any(Path(x).name.startswith('08_') for x in p['frozen_director_materials']))
            else:
                self.assertNotIn('frozen_director_materials',p);self.assertNotIn('thresholds',p['scorecard'])
                self.assertNotIn('reviews',p);self.assertNotIn('qc_review',p['director_packet']['segments'][0]['director_plan'])
                self.assertNotIn('final_prompt',p['director_packet']['segments'][0])
        self.assertEqual(len([p for role,p in calls if role in JUDGES]),3)
        self.assertEqual(len(list((self.root/'run/sealed_initial_reviews').rglob('*.json'))),3)
    def test_missing_judge_evidence_is_error_not_two_of_three_pass(self):
        r=self.workflow(SyntheticActor(bad_judge=True)).run_case(case());self.assertEqual(r['status'],'INFRA_FAIL');self.assertIsNone(r['metrics']);self.assertFalse(r['hard_report']['passed'])
    def test_invalid_plan_error_cannot_be_substituted_or_approved(self):
        c=case();r=self.workflow(SyntheticActor(invalid_plan=True)).run_case(c);self.assertEqual(r['status'],'INFRA_FAIL')
        core=read(self.root/'run/runtime'/('lab_'+c['case_id']+'.json'));self.assertFalse(any(h['action']=='approve' for h in core['history']))
    def test_production_assets_not_accepted_by_auto_fixture(self):
        c=case();c['assets_policy']='REAL_PRODUCTION';r=self.workflow(SyntheticActor()).run_case(c);self.assertEqual(r['status'],'ERROR')
    def test_budget_is_real_call_count_not_fake_completion(self):
        actor=SyntheticActor();budget=BudgetExecutor(actor,1);r=self.workflow(budget).run_case(case());self.assertEqual(r['status'],'ERROR');self.assertEqual(budget.count,1)
    def test_all_scales_but_no_threshold_are_given_to_judges(self):
        c=public_scorecard();self.assertIn('ai_smell_scale',c);self.assertIn('score_scale',c);self.assertIn('evidence_policy',c);self.assertNotIn('thresholds',c)
    def test_stored_metrics_must_equal_actual_independent_scores(self):
        r=self.workflow(SyntheticActor()).run_case(case());r['metrics']['total']=5
        with self.assertRaises(ValueError):verify_case_record(r)
    def test_missing_runtime_or_self_asserted_hard_pass_never_substitutes_evidence(self):
        r=self.workflow(SyntheticActor()).run_case(case())
        missing=deepcopy(r);missing.pop('runtime_document')
        with self.assertRaises(ValueError):verify_case_record(missing)
        contradictory=deepcopy(r);contradictory['hard_report']['errors']=['实际QC失败']
        with self.assertRaises(ValueError):verify_case_record(contradictory)
        r['runtime_document']['segments'][0]['qc_report']=None
        # 即便篡改者同步重算摘要，也不能令不完整硬证据变成PASS。
        r['hard_report']=hard_evidence(r['runtime_document'])
        r['metrics']=case_metrics(r['reviews'],True)
        with self.assertRaises(ValueError):verify_case_record(r)

# 人工审批测试造出仅临时机制数据，不使用任何真实用户身份/评分。
@lru_cache(maxsize=1)
def runtime_template():
    class SingleSegmentActor(SyntheticActor):
        def call(self,role,payload,instruction,schema):
            if role=='director_under_test' and '仅按戏剧Beat' in payload['task']:
                return {'mapping':support.mapping(count=1)}
            return super().call(role,payload,instruction,schema)
    # 模板真正通过冻结worker、QC及完整状态链；只生成一次，离开临时目录后保留内存副本。
    with tempfile.TemporaryDirectory() as name:
        root=Path(name);lab=DirectorLab(root/'lab',executor_identity='SYNTHETIC_TEST_ONLY');lab.initialize()
        workflow=FrozenWorkflow(lab.versions.snapshot(),root/'runtime_template',SingleSegmentActor(),CONFIG,'SYNTHETIC_TEST_ONLY')
        r=workflow.run_case(case())
        if r['status']!='COMPLETE':raise AssertionError(r.get('error'))
        verify_case_record(r)
        return deepcopy(r['runtime_document'])

def scored(c,identity='SYNTHETIC_TEST_ONLY'):
    doc=deepcopy(runtime_template());doc['script']=c['script']
    doc['config']['max_duration_sec']=doc['state']['max_duration_sec']=c['profile']
    # 此变体只验证文档/聚合合同；台词与导演内容不经真实艺术评判。
    seg=doc['segments'][0];seg['script_span']=c['script']
    seg['start_content']=seg['end_content']=c['script']
    packet=clean_packet(doc);reviews={j:fake_judgment(packet) for j in JUDGES};hard=hard_evidence(doc)
    if not hard['passed']:raise AssertionError(hard['errors'])
    result={'case':deepcopy(c),'input_hash':digest(c),'judge_policy_hash':judge_policy_hash(),'executor_identity':identity,'status':'COMPLETE','metrics':case_metrics(reviews,hard['passed']),'reviews':reviews,'hard_report':hard,'director_packet':packet,'runtime_document':doc,'workflow_mode':'SYNTHETIC_BENCHMARK_ONLY'}
    verify_case_record(result)
    return result

class HumanGateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.lab=DirectorLab(self.root,executor_identity='SYNTHETIC_TEST_ONLY');self.lab.initialize()
        self.cases=[{**case(),'case_id':'new_'+uuid4().hex[:10],'script':'合成机制输入'+uuid4().hex+uuid4().hex,'origin':'HUMAN_GOLDEN'} for _ in range(10)]
        state=self.lab.versions.state();state['release_stage']='HUMAN_GOLDEN_PENDING';self.lab.versions.save(state)
        with patch('director_lab.loop.generate_cases',side_effect=self.generated_holdout),patch.object(self.lab,'_eval',side_effect=lambda cs,*a:{c['case_id']:scored(c) for c in cs}):
            self.lab._make_human_cohort(self.lab.versions.state(),None)
        self.cohort=self.lab.versions.state()['human_cohort'];self.folder=self.root/'human'/self.cohort
    def tearDown(self):self.temp.cleanup()
    def generated_holdout(self,*args,initial_cases=None,checkpoint=None,**kwargs):
        # 模拟checkpoint合同；恢复时原10例直接沿用，不能创建另一批。
        cases=deepcopy(initial_cases or self.cases)
        if checkpoint is not None:checkpoint(cases)
        return cases
    def review(self):
        r=read(self.folder/'human_review_template.json');r['reviewer']='合成测试身份，非真实人工';r['source_ref']='SYNTHETIC_TEST_FIXTURE'
        for e in r['reviews']:e.update(scores={d:4.5 for d in DIMENSIONS},ai_smell=0,decision='APPROVE',feedback='机制测试虚构反馈，不是实际人工评审。')
        r['final_candidate_approval']='APPROVE_RC';return r
    def rounds(self,n):
        state=self.lab.versions.state()
        for _ in range(n):
            rid='round_'+uuid4().hex[:10];inputs=deepcopy(frozen_cases(state['frozen_dataset_hash']))
            index=NoveltyIndex(self.root/'novelty.json')
            for phase in ('EXPLORATION','ADVERSARIAL'):
                for _ in range(5):
                    c={**case(),'script':'仅机制随机输入'+uuid4().hex+uuid4().hex,'origin':phase}
                    index.reserve(c,phase);inputs.append(c)
            results={c['case_id']:scored(c) for c in inputs};expected=[c['case_id'] for c in inputs]
            report={'round_id':rid,'version':state['active'],'content_hash':state['versions'][state['active']]['content_hash'],'judge_policy_hash':judge_policy_hash(),'executor_identity':'SYNTHETIC_TEST_ONLY','cases':results,'expected_ids':expected,'release_gate':release_gate(results,expected,CONFIG),'mechanism_fixture':'SYNTHETIC_TEST_ONLY'}
            folder=self.root/'rounds'/rid;write(folder/'inputs.json',inputs)
            path=folder/'report.json';write(path,report);state['rounds'].append({'round_id':rid,'report_sha256':digest(path.read_bytes()),'inputs_sha256':digest((folder/'inputs.json').read_bytes())})
        self.lab.versions.save(state)
    def test_auto_pass_alone_cannot_become_release_candidate(self):
        self.rounds(3);self.lab._refresh_stage();self.assertEqual(self.lab.status()['release_stage'],'HUMAN_GOLDEN_REVIEW')
    def test_round_claiming_pass_cannot_omit_frozen_case_even_with_resealed_hashes(self):
        self.rounds(1);state=self.lab.versions.state();item=state['rounds'][-1]
        folder=self.root/'rounds'/item['round_id'];inputs=read(folder/'inputs.json');report=read(folder/'report.json')
        removed=inputs[0]['case_id'];inputs=inputs[1:]
        del report['cases'][removed];report['expected_ids'].remove(removed)
        report['release_gate']=release_gate(report['cases'],report['expected_ids'],CONFIG)
        self.assertTrue(report['release_gate']['passed'])
        write(folder/'inputs.json',inputs);write(folder/'report.json',report)
        item.update(inputs_sha256=digest((folder/'inputs.json').read_bytes()),report_sha256=digest((folder/'report.json').read_bytes()))
        self.lab.versions.save(state)
        with self.assertRaisesRegex(ValueError,'Frozen全量'):self.lab._streak(self.lab.versions.state())
    def test_round_missing_novelty_registration_does_not_count_as_pass(self):
        self.rounds(1);rows=read(self.root/'novelty.json')
        rows=[r for r in rows if r['phase']!='EXPLORATION'];write(self.root/'novelty.json',rows)
        with self.assertRaisesRegex(ValueError,'新颖度/分区'):self.lab._streak(self.lab.versions.state())
    def test_single_case_contract_mismatch_rejects_streak_even_when_round_resealed(self):
        self.rounds(1);original_state=self.lab.versions.state();item=original_state['rounds'][-1]
        path=self.root/'rounds'/item['round_id']/'report.json';original=read(path)
        for key in ('judge_policy_hash','executor_identity'):
            with self.subTest(key=key):
                state=deepcopy(original_state);report=deepcopy(original)
                cid=next(iter(report['cases']));report['cases'][cid][key]='DIFFERENT_SYNTHETIC_CONTRACT'
                # 模拟攻击者重封摘要；分数仍满足所有数值门，合同混用也必须拒绝。
                self.assertTrue(report['release_gate']['passed'])
                write(path,report);state['rounds'][-1]['report_sha256']=digest(path.read_bytes());self.lab.versions.save(state)
                with self.assertRaisesRegex(ValueError,'同批案例'):self.lab._streak(self.lab.versions.state())
    def test_single_holdout_contract_mismatch_cannot_keep_rc_after_all_summary_hashes_resealed(self):
        self.rounds(3);self.lab.save_human_review(self.review())
        original_state=self.lab.versions.state();self.assertEqual(original_state['release_stage'],'RELEASE_CANDIDATE')
        results_path=self.folder/'sealed_automatic_results.json';manifest_path=self.folder/'sealed_manifest.json'
        original_results=read(results_path);original_manifest=read(manifest_path)
        for key in ('judge_policy_hash','executor_identity'):
            with self.subTest(key=key):
                state=deepcopy(original_state);results=deepcopy(original_results);manifest=deepcopy(original_manifest)
                cid=next(iter(results));results[cid][key]='DIFFERENT_SYNTHETIC_CONTRACT'
                write(results_path,results);manifest['sealed_results_sha256']=digest(results_path.read_bytes())
                manifest['automatic_report_hash']=digest(results)
                write(manifest_path,manifest);state['human_manifest_sha256']=digest(manifest_path.read_bytes());self.lab.versions.save(state)
                with self.assertRaisesRegex(ValueError,'同批案例'):self.lab.status()
    def test_rule_change_between_cases_makes_whole_round_fail_not_streak(self):
        policy=judge_policy_hash();hash_calls=[]
        def changing_policy():
            hash_calls.append(True)
            return policy if len(hash_calls)==1 else 'POLICY_CHANGED_AFTER_BATCH_START'
        def generate(_budget,index,phase,count,*args,**kwargs):
            inputs=[]
            for _ in range(count):
                c={**case(),'script':'仅机制中途换合同'+uuid4().hex+uuid4().hex,'origin':phase}
                index.reserve(c,phase);inputs.append(c)
            return inputs
        with patch.object(self.lab,'_require_executor',return_value=BudgetExecutor(SyntheticActor(),240)),patch('director_lab.loop.generate_cases',side_effect=generate),patch.object(self.lab,'_eval',side_effect=lambda cs,*a:{c['case_id']:scored(c) for c in cs}),patch('director_lab.loop.judge_policy_hash',side_effect=changing_policy):
            result=self.lab.run_round()
        self.assertFalse(result['release_gate']['passed'])
        self.assertEqual(result['consecutive_passes'],0)
        self.assertTrue(any('整轮执行中Judge合同发生变化' in r for r in result['release_gate']['reasons']))
        self.assertNotEqual(result['release_stage'],'RELEASE_CANDIDATE')
    def test_human_evaluation_interruption_resumes_same_first_ten_inputs(self):
        state=self.lab.versions.state();state['human_cohort']=None
        state['release_stage']='HUMAN_GOLDEN_PENDING';self.lab.versions.save(state)
        with patch('director_lab.loop.generate_cases',side_effect=self.generated_holdout),patch.object(self.lab,'_eval',side_effect=RuntimeError('仅机制测试：评估中断')):
            with self.assertRaises(RuntimeError):self.lab._make_human_cohort(self.lab.versions.state(),None)
        pending=self.lab.versions.state();cohort=pending['human_cohort'];folder=self.root/'human'/cohort
        original=read(folder/'inputs.json');original_sha=pending['human_inputs_sha256']
        self.assertEqual(len(original),10);self.assertEqual(pending['release_stage'],'HUMAN_GOLDEN_PENDING')
        with patch('director_lab.loop.generate_cases',side_effect=self.generated_holdout) as generate,patch.object(self.lab,'_eval',side_effect=lambda cs,*a:{c['case_id']:scored(c) for c in cs}):
            self.lab._make_human_cohort(pending,None)
        recovered=self.lab.versions.state()
        self.assertEqual(recovered['human_cohort'],cohort)
        self.assertEqual(generate.call_args.kwargs['initial_cases'],original)
        self.assertEqual(read(folder/'inputs.json'),original)
        self.assertEqual(recovered['human_inputs_sha256'],original_sha)
        manifest=read(folder/'sealed_manifest.json')
        self.assertEqual(set(manifest['case_map'].values()),{c['case_id'] for c in original})
        self.assertEqual(len(list((folder/'blind_packets').glob('*.json'))),10)
    def test_human_full_approval_without_continuous_auto_pass_not_rc(self):
        self.lab.save_human_review(self.review());self.assertNotEqual(self.lab.status()['release_stage'],'RELEASE_CANDIDATE')
    def test_three_rounds_and_full_explicit_human_approval_rc_only_in_fixture(self):
        self.rounds(3);self.lab.save_human_review(self.review());self.assertEqual(self.lab.status()['release_stage'],'RELEASE_CANDIDATE')
    def test_pending_and_missing_scores_not_assumed_approval(self):
        self.rounds(3);r=self.review();r['reviews'][0]['decision']='PENDING';self.lab.save_human_review(r);self.assertNotEqual(self.lab.status()['release_stage'],'RELEASE_CANDIDATE')
        r=self.review();r['reviews'][0]['scores']['timing']=None;self.lab.save_human_review(r);self.assertNotEqual(self.lab.status()['release_stage'],'RELEASE_CANDIDATE')
    def test_final_candidate_approval_is_separate_from_case_approval(self):
        self.rounds(3);r=self.review();r['final_candidate_approval']='PENDING';self.lab.save_human_review(r);self.assertNotEqual(self.lab.status()['release_stage'],'RELEASE_CANDIDATE')
    def test_human_reject_resets_streak_and_invalidates_cohort(self):
        self.rounds(3);r=self.review();r['reviews'][0]['decision']='REJECT';self.lab.save_human_review(r)
        self.assertIsNone(self.lab.versions.state()['human_cohort']);self.assertEqual(self.lab._streak(self.lab.versions.state()),0)
        with self.assertRaises(ValueError):self.lab.save_human_review(self.review())
    def test_same_ten_packets_no_threshold_version_or_judge_leak(self):
        files=list((self.folder/'blind_packets').glob('*.json'));self.assertEqual(len(files),10)
        for f in files:
            p=read(f);self.assertEqual(set(p),{'script','segments'});self.assertNotIn('scores',p);self.assertNotIn('content_hash',p);self.assertNotIn('version',p)
    def test_tamper_packet_or_sealed_manifest_rejected(self):
        file=self.folder/'blind_packets/H01.json';write(file,{'script':'改掉了','segments':[]})
        with self.assertRaises(ValueError):self.lab.save_human_review(self.review())
    def test_duplicate_case_review_rejected(self):
        r=self.review();r['reviews'][0]=deepcopy(r['reviews'][1])
        with self.assertRaises(ValueError):self.lab.save_human_review(r)
    def test_synthetic_origin_cannot_claim_manual_review(self):
        r=self.review();r['origin']='SYNTHETIC_TEST_ONLY'
        with self.assertRaises(Exception):self.lab.save_human_review(r)
    def test_rc_label_not_trusted_after_actual_review_tampered(self):
        self.rounds(3);self.lab.save_human_review(self.review());state=self.lab.versions.state();p=Path(state['latest_human_review']['path']);r=read(p);r['reviews'][0]['ai_smell']=5;write(p,r)
        with self.assertRaises(ValueError):self.lab.status()
    def test_low_scored_holdout_not_discarded_to_cherry_pick(self):
        state=self.lab.versions.state();state['human_cohort']=None;self.lab.versions.save(state)
        def low(cs,*a):
            rs={c['case_id']:scored(c) for c in cs};cid=cs[0]['case_id']
            for review in rs[cid]['reviews'].values():review['scores']={d:2 for d in DIMENSIONS}
            rs[cid]['metrics']=case_metrics(rs[cid]['reviews'],True);return rs
        with patch('director_lab.loop.generate_cases',side_effect=self.generated_holdout),patch.object(self.lab,'_eval',side_effect=low):self.lab._make_human_cohort(self.lab.versions.state(),None)
        state=self.lab.versions.state();folder=self.root/'human'/state['human_cohort'];self.assertEqual(len(list((folder/'blind_packets').glob('*.json'))),10)
        self.assertFalse(read(folder/'sealed_manifest.json')['automatic_gate']['passed']);self.assertFalse(self.lab._human_pass(state))

if __name__=='__main__':unittest.main()
