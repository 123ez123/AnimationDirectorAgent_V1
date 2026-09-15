"""仅运行固定15例第一艺术基线；不学习规则、不触发人工批次或RC。"""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,as_completed
from statistics import mean
import sys
import threading
import time
from .common import ROOT,JUDGES,DIMENSIONS,read,write,digest,stamp,lock
from .datasets import frozen_cases,NoveltyIndex,generate_cases
from .contracts import judge_policy_hash,verify_batch_contract,verify_case_record
from .workflow import FrozenWorkflow,BudgetExecutor,error_kind,STAGES
from .executor import IsolatedExecutor,OutputSchemaError
from .loop import DirectorLab

class PersistentBudget(BudgetExecutor):
    def __init__(self,executor,limit,path):
        super().__init__(executor,limit);self.path=path
        self.count=read(path)['count'] if path.exists() else 0
    def _reserve(self):
        with self._lock:
            if self.count>=self.limit:raise ValueError('本基线累计调用预算已耗尽，resume不能重置')
            self.count+=1;write(self.path,{'count':self.count,'limit':self.limit})

class BaselineRound:
    def __init__(self,lab):
        self.lab=lab;self.folder=lab.root/'baseline_round1';self.folder.mkdir(parents=True,exist_ok=True)
        self.path=self.folder/'state.json';self.execution=read(ROOT/'execution_config.json');self._lock=threading.RLock()
    def _save(self):
        with self._lock:write(self.path,self.state)
    def _report(self,results,elapsed=0):
        inputs=read(self.folder/'inputs.json');valid={};harness=[]
        for cid,r in results.items():
            if r['status']=='COMPLETE':
                try:verify_case_record(r);verify_batch_contract({cid:r},self.state['judge_policy_hash'],self.lab.identity);valid[cid]=r
                except Exception as error:harness.append({'case_id':cid,'error':str(error)})
        missing=15-len(inputs);infra=[{'case_id':cid,'stage':r.get('failed_stage'),'kind':r.get('outcome'),'retry_counts':r.get('retry_counts',{}),'elapsed_sec':r.get('elapsed_this_invocation_sec'),'stage_timings':r.get('stage_timings')} for cid,r in results.items() if r['status']=='INFRA_FAIL']
        timings={}
        for stage in STAGES:
            rows=[r.get('stage_timings',{}).get(stage,{}) for r in results.values()]
            timings[stage]={'work_duration_sec':sum(r.get('duration_sec',0) for r in rows),'attempts':sum(r.get('attempts',0) for r in rows),'retry_count':sum(r.get('retry_count',0) for r in rows),'note':'累计阶段工作耗时；并发任务相加，不等于整轮墙钟耗时'}
        complete=len(inputs)==15 and len(valid)==15 and not harness
        arts=None
        if complete:
            arts={'overall':mean(r['metrics']['total'] for r in valid.values()),'dimensions':{d:mean(r['metrics']['dimensions'][d] for r in valid.values()) for d in DIMENSIONS},'ai_smell_mean':mean(r['metrics']['ai_smell'] for r in valid.values()),'case_scores':{cid:r['metrics'] for cid,r in valid.items()}}
        report={'name':'Baseline Round 1','created_at':stamp(),'expected_total':15,'frozen_total':5,'exploration_total':5,'adversarial_total':5,'inputs_generated':len(inputs),'inputs_pending':missing,'valid_scored_count':len(valid),'infra_fail_count':len(infra)+sum(f['kind'] in ('INFRA_TIMEOUT','MODEL_ERROR') for f in self.state['generation_failures']),'quality_fail_scored_count':sum(r.get('outcome')=='QUALITY_FAIL' for r in valid.values()),'quality_fail_unscored_count':sum(r['status']=='QUALITY_FAIL' for r in results.values()),'harness_error_count':len(harness)+sum(r.get('outcome')=='HARNESS_ERROR' for r in results.values())+sum(f['kind']=='HARNESS_ERROR' for f in self.state['generation_failures']),'baseline_complete':complete,'art_summary':arts,'cases':results,'infra_failures':infra,'generation_failures':self.state['generation_failures'],'invalid_evidence':harness,'stage_timings':timings,'screenwriting_events':self.state.get('generation_events',[]),'elapsed_this_invocation_sec':elapsed,'cumulative_model_calls':self.budget.count,'skill_engineer_locked':True,'release_candidate':False,'version':self.state['version'],'judge_policy_hash':self.state['judge_policy_hash'],'executor_identity':self.lab.identity}
        report['model_error_count']=sum(r.get('outcome')=='MODEL_ERROR' for r in results.values())+sum(f['kind']=='MODEL_ERROR' for f in self.state['generation_failures'])
        report['manual_generation_continuations']=self.state.get('manual_generation_continuations',[])
        write(self.folder/'report.json',report);return report
    def run(self,manual_continue_reason=None):
        with lock(self.folder/'baseline.lock'):
            started=time.monotonic();v=self.lab.versions.state()
            binding={'version':v['active'],'content_hash':v['versions'][v['active']]['content_hash'],'judge_policy_hash':judge_policy_hash(),'executor_identity':self.lab.identity,'frozen_dataset_hash':v['frozen_dataset_hash']}
            if self.path.exists():
                self.state=read(self.path)
                if any(self.state[k]!=x for k,x in binding.items()):raise ValueError('固定首轮基线输入/导演/Judge合同改变，不能混入旧评分')
            else:
                self.state={**binding,'generation_failures':[],'generation_attempts':{},'generation_infra_counts':{},'generation_events':[],'created_at':stamp(),'status':'RUNNING'}
                write(self.folder/'inputs.json',frozen_cases(v['frozen_dataset_hash']),exclusive=True);self._save()
            self.state.setdefault('generation_infra_counts',{});self.state.setdefault('generation_events',[])
            self.state.setdefault('manual_generation_continuations',[])
            manual_slot=None
            if manual_continue_reason:
                # 人工续跑不是自动重试：不清空失败计数，只为一个已耗尽位点放行一次。
                exhausted=[f['slot'] for f in self.state['generation_failures'] if f['kind'] in ('INFRA_TIMEOUT','MODEL_ERROR')]
                used={x['slot'] for x in self.state['manual_generation_continuations']}
                available=[slot for slot in exhausted if slot not in used]
                if not available:raise ValueError('没有可人工续跑的已耗尽基础设施位点')
                manual_slot=available[0]
                self.state['manual_generation_continuations'].append({'slot':manual_slot,'reason':manual_continue_reason,'at':stamp(),'status':'AUTHORIZED_NOT_CONSUMED'})
                self.state['status']='RUNNING';self._save()
            # 编剧调用中断也消费一次失败预算，防止反复重启绕过最多2次重试。
            for event in self.state['generation_events']:
                if event['status']=='STARTED':
                    event.update(status='ERROR',error_kind='INFRA_TIMEOUT',duration_sec=None,historical_duration_unknown=True,error='上次宿主中断，未确认编剧输出完成')
                    key=event['slot'];self.state['generation_infra_counts'][key]=self.state['generation_infra_counts'].get(key,0)+1
                    if self.state['generation_infra_counts'][key]>self.execution['infra_retries_max'] and not any(f['slot']==key for f in self.state['generation_failures']):
                        self.state['generation_failures'].append({'slot':key,'stage':'SCREENWRITING','kind':'INFRA_TIMEOUT','retries':self.execution['infra_retries_max'],'duration_sec':None,'error':'宿主中断累计重试耗尽'})
            self._save()
            self.budget=PersistentBudget(self.lab.executor,self.lab.config['generation']['calls_per_round_max'],self.folder/'call_budget.json')
            inputs=read(self.folder/'inputs.json')
            if len(inputs)<15:
                for phase in ('EXPLORATION','ADVERSARIAL'):
                    initial=[c for c in inputs if c['origin']==phase]
                    if len(initial)==5:continue
                    outer=self
                    class Writer:
                        def call(self,*args,**kwargs):
                            key=phase+':'+str(len([c for c in read(outer.folder/'inputs.json') if c['origin']==phase]))
                            failures_now=outer.state['generation_infra_counts'].get(key,0)
                            manual=key==manual_slot and any(x['slot']==key and x['status']=='AUTHORIZED_NOT_CONSUMED' for x in outer.state['manual_generation_continuations'])
                            if failures_now>outer.execution['infra_retries_max'] and not manual:raise ValueError('编剧阶段基础设施重试已耗尽')
                            if manual:
                                next(x for x in outer.state['manual_generation_continuations'] if x['slot']==key and x['status']=='AUTHORIZED_NOT_CONSUMED').update(status='CONSUMED',consumed_at=stamp())
                                outer._save()
                            while True:
                                attempt=outer.state['generation_attempts'].get(key,0)+1
                                outer.state['generation_attempts'][key]=attempt;outer._save()
                                t0=time.monotonic();event={'stage':'SCREENWRITING','slot':key,'attempt':attempt,'retry_index':outer.state['generation_infra_counts'].get(key,0),'manual_continuation':manual,'status':'STARTED','started_at':stamp()};outer.state['generation_events'].append(event);outer._save()
                                try:
                                    response=outer.budget.call(*args,**kwargs)
                                    if response['category']!=args[1]['category']:raise OutputSchemaError('编剧响应改变了本例指定类别')
                                    event.update(status='COMPLETE',duration_sec=time.monotonic()-t0);outer._save();return response
                                except Exception as error:
                                    kind=error_kind(error)
                                    event.update(status='ERROR',error_kind=kind,duration_sec=time.monotonic()-t0)
                                    failures=outer.state['generation_infra_counts'].get(key,0)
                                    if kind in ('INFRA_TIMEOUT','MODEL_ERROR'):outer.state['generation_infra_counts'][key]=failures+1
                                    if kind not in ('INFRA_TIMEOUT','MODEL_ERROR') or failures>=outer.execution['infra_retries_max']:
                                        outer.state['generation_failures'].append({'slot':key,'stage':'SCREENWRITING','kind':kind,'retries':min(failures,outer.execution['infra_retries_max']),'duration_sec':sum(e.get('duration_sec') or 0 for e in outer.state['generation_events'] if e['slot']==key),'error':str(error)});outer._save();raise
                    base=[c for c in inputs if c['origin']!=phase]
                    def checkpoint(cases):write(self.folder/'inputs.json',base+cases)
                    try:
                        cases=generate_cases(Writer(),NoveltyIndex(self.lab.root/'novelty.json',self.lab.config['generation']['novelty_similarity_max']),phase,5,self.lab.config['generation']['attempts_max'],initial_cases=initial,checkpoint=checkpoint)
                        inputs=base+cases;write(self.folder/'inputs.json',inputs)
                    except Exception as error:
                        if not any(f['slot'].startswith(phase+':') for f in self.state['generation_failures']):
                            self.state['generation_failures'].append({'slot':phase+':'+str(len(initial)),'stage':'SCREENWRITING','kind':error_kind(error),'retries':0,'duration_sec':sum(e.get('duration_sec') or 0 for e in self.state['generation_events'] if e['slot'].startswith(phase+':')),'error':str(error)})
                        self.state['status']='GENERATION_BLOCKED';self._save();return self._report({},time.monotonic()-started)
            inputs=read(self.folder/'inputs.json')
            fixed=frozen_cases(v['frozen_dataset_hash'])
            if len(inputs)!=15 or len({c['case_id'] for c in inputs})!=15 or any(c not in inputs for c in fixed) or any(sum(c['origin']==p for c in inputs)!=5 for p in ('EXPLORATION','ADVERSARIAL')):raise ValueError('固定基线必须精确Frozen5＋Exploration5＋Adversarial5')
            input_hash=digest((self.folder/'inputs.json').read_bytes())
            if self.state.get('inputs_sha256') and self.state['inputs_sha256']!=input_hash:raise ValueError('基线输入被改写')
            self.state['inputs_sha256']=input_hash;self._save();results={}
            def evaluate(c):
                folder=self.folder/'evaluation'/c['case_id'];old=folder/'cases'/(c['case_id']+'.json')
                if old.exists():
                    r=read(old)
                    if r['status']=='COMPLETE':verify_case_record(r);return r
                return FrozenWorkflow(self.lab.versions.snapshot(self.state['version']),folder,self.budget,self.lab.config,self.lab.identity,self.execution).run_case(c)
            with ThreadPoolExecutor(max_workers=self.execution['baseline_case_workers']) as pool:
                futures={pool.submit(evaluate,c):c for c in inputs}
                for future in as_completed(futures):
                    c=futures[future]
                    try:r=future.result()
                    except Exception as error:r={'case':c,'status':'ERROR','outcome':'HARNESS_ERROR','metrics':None,'reviews':{},'failed_stage':'HARNESS','error':str(error)}
                    results[c['case_id']]=r
                    report=self._report(results,time.monotonic()-started)
                    print('BASELINE_PROGRESS',report['valid_scored_count'],'/15','INFRA_FAIL',report['infra_fail_count'],flush=True)
            report=self._report(results,time.monotonic()-started)
            self.state['status']='COMPLETE' if report['baseline_complete'] else 'INCOMPLETE';self._save();return report

if __name__=='__main__':
    args=sys.argv[1:];manual=None
    if '--manual-continue' in args:
        args.remove('--manual-continue');manual='用户明确要求继续；仅一次人工续跑，原自动重试记录保留。'
    workspace=Path(args[0]) if args else ROOT/'workspaces/timeout_baseline'
    executor=IsolatedExecutor(audit_dir=workspace/'calls')
    lab=DirectorLab(workspace,executor=executor)
    if not lab.versions.state_path.exists():lab.initialize()
    result=BaselineRound(lab).run(manual_continue_reason=manual)
    print('BASELINE_RESULT',result['valid_scored_count'],'/15','COMPLETE',result['baseline_complete'],'INFRA_FAIL',result['infra_fail_count'],flush=True)
