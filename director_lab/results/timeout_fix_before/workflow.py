"""正常导演流程在独立回归世界中执行；真实五例和用户确认从不读写。"""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import subprocess
import sys
from .common import ROOT,DIMENSIONS,JUDGES,read,write,digest,validate
from .contracts import role_instruction,role_schema,clean_packet,validate_judgment,judge_policy_hash
from .gates import case_metrics
from .hard_rules import hard_evidence

class BudgetExecutor:
    def __init__(self,executor,limit):
        self.executor=executor;self.limit=limit;self.count=0
        import threading
        self._lock=threading.Lock()
    def call(self,*args,**kwargs):
        with self._lock:
            if self.count>=self.limit:raise ValueError('本轮模型调用预算已到，不能用假结果继续')
            self.count+=1
        return self.executor.call(*args,**kwargs)

def core_material(snapshot):
    files=['AGENT.md']+[str(p.relative_to(snapshot)) for p in sorted((snapshot/'modules').glob('*.md'))]+['config/defaults.json','config/qc_rules.json','prompts/director_plan_template.md']
    return {name:(snapshot/name).read_text(encoding='utf-8') for name in files}

def public_scorecard():
    card=read(ROOT/'scorecard.json')
    return {k:card[k] for k in ('dimensions','score_scale','ai_smell_scale','evidence_policy','scoring_principles') if k in card}

class FrozenWorkflow:
    def __init__(self,snapshot,workdir,executor,config,identity):
        self.snapshot=Path(snapshot).resolve();self.workdir=Path(workdir).resolve();self.executor=executor;self.config=config;self.identity=identity
    def _core(self,cid,action,**kwargs):
        request={'action':action,'project_id':'lab_'+cid,**kwargs}
        result=subprocess.run([sys.executable,str(ROOT/'frozen_worker.py'),str(self.snapshot),str(self.workdir/'runtime')],input=json.dumps(request,ensure_ascii=False),text=True,capture_output=True,cwd=self.snapshot,timeout=30)
        if result.returncode:raise ValueError('冻结运行时拒绝：'+result.stderr[-1800:])
        return json.loads(result.stdout)['doc']
    def _director(self,payload,stage):
        instruction=role_instruction('director_under_test')+'\n规范只来自本次冻结快照材料。当前任务阶段：'+stage
        return self.executor.call('director_under_test',{'frozen_director_materials':core_material(self.snapshot),**payload},instruction,role_schema('director_under_test',stage))
    def run_case(self,case):
        cid=case['case_id'];result={'case':case,'input_hash':digest(case),'judge_policy_hash':judge_policy_hash(),'executor_identity':self.identity,'status':'ERROR','metrics':None,'reviews':{},'workflow_mode':'SYNTHETIC_BENCHMARK_ONLY'}
        try:
            if case['assets_policy']!='NO_EXTERNAL_ASSETS_SYNTHETIC':raise ValueError('自动夹具只接收无外部资产的独立测试世界')
            doc=self._core(cid,'create',script=case['script'],profile=case['profile'])
            prep=self._director({'script':case['script'],'profile':case['profile'],'task':'只做完整剧本理解和待确认资产列表；此时禁止拆段、拍摄方案与Prompt。'},'prepare')
            validate('preparation',prep);doc=self._core(cid,'prepare',**prep)
            map_payload={'script':case['script'],'understanding':doc['understanding'],'asset_manifest':doc['assets'],'profile':case['profile'],'task':'项目资产门已完成；仅按戏剧Beat和配置时长提交段落地图，不交逐镜方案。start_content和end_content必须逐字摘取原剧本连续原文，不能改写或概述。'}
            for map_attempt in range(self.config['generation']['qc_retries_max']+1):
                mapping=self._director(map_payload,'map')
                try:
                    validate('mapping',mapping)
                    if len(mapping['mapping'])>self.config['generation']['segments_max']:raise ValueError('段数超本轮预算，不能只评首段')
                    doc=self._core(cid,'map',mapping=mapping['mapping']);break
                except ValueError as error:
                    if map_attempt==self.config['generation']['qc_retries_max']:raise
                    # 只回传原导演自己的硬校验错误；不能借Judge答案帮助修正。
                    map_payload.update(rejected_mapping=mapping,own_validation_error=str(error))
            while doc['state']['state']!='PROJECT_COMPLETE':
                current=doc['segments'][doc['state']['current_segment']-1]
                if doc['state']['state']!='DIRECTOR_PLAN':raise ValueError('当前段资产门或状态不允许导演设计')
                for attempt in range(self.config['generation']['qc_retries_max']+1):
                    current=doc['segments'][doc['state']['current_segment']-1]
                    previous=doc['segments'][doc['state']['current_segment']-2]['director_plan']['continuity']['end'] if doc['state']['current_segment']>1 else None
                    p=self._director({'script':doc['script'],'understanding':doc['understanding'],'current_segment':{k:current[k] for k in ('segment_id','estimated_duration_sec','dramatic_goal','emotion_curve','script_span','required_assets')},'assets':current['asset_snapshot'],'previous_end':previous,'own_qc_report':current['qc_report'],'task':'只设计当前段；qc_passed必须false；逐项原QC作者自审。不看Judge标准，不提前设计未来段或输出最终Prompt。'},'plan')
                    try:
                        doc=self._core(cid,'plan',plan=p,reason='正常导演原QC自我修正' if attempt else None)
                        if doc['state']['state']=='WAIT_USER_APPROVAL':break
                    except ValueError as error:
                        if attempt==self.config['generation']['qc_retries_max']:raise
                        # Schema失败并未写入运行时，把自己的硬校验错误交回Director而非Judge评语。
                        retry=self._director({'script':doc['script'],'current_segment':{k:current[k] for k in ('segment_id','estimated_duration_sec','dramatic_goal','emotion_curve','script_span','required_assets')},'assets':current['asset_snapshot'],'previous_end':previous,'rejected_plan':p,'own_validation_error':str(error),'task':'修正当前方案硬错误，不增镜头配额。'},'plan')
                        doc=self._core(cid,'plan',plan=retry,reason='正常导演硬校验自我修正' if current['director_plan'] else None)
                        if doc['state']['state']=='WAIT_USER_APPROVAL':break
                if doc['state']['state']!='WAIT_USER_APPROVAL':raise ValueError('原去AI味QC未通过')
                # 保存确认前方案证据；仅隔离测试夹具负责继续，不冒充任何用户消息。
                receipt={'origin':'SYNTHETIC_BENCHMARK_FIXTURE','scope':'THIS_LAB_SEGMENT_ONLY','segment_id':current['segment_id'],'plan_hash':digest(doc['segments'][doc['state']['current_segment']-1]['director_plan']),'not_human_approval':True}
                write(self.workdir/'synthetic_receipts'/cid/(current['segment_id']+'.json'),receipt,exclusive=True)
                doc=self._core(cid,'advance',workflow_mode='SYNTHETIC_BENCHMARK_ONLY')
            packet=clean_packet(doc);write(self.workdir/'director_packets'/(cid+'.json'),packet,exclusive=True)
            # 不给Judge作者自审、版本、其它Judge结果或release分数门槛。
            payload={'director_packet':packet,'scorecard':public_scorecard(),'failure_taxonomy':read(ROOT/'taxonomy.json'),'task':'独立初评完整剧本与全部段；JSONPointer相对于director_packet根，初评不可协商。'}
            def judge(role):
                response=self.executor.call(role,deepcopy(payload),role_instruction(role),role_schema(role))
                write(self.workdir/'sealed_initial_reviews'/cid/(role+'.json'),response,exclusive=True)
                return role,validate_judgment(response,packet)
            with ThreadPoolExecutor(max_workers=3) as pool:
                reviews=dict(pool.map(judge,JUDGES))
            if result['judge_policy_hash']!=judge_policy_hash():raise ValueError('评审合同在执行中发生变化，本例作废')
            hard=self._hard(doc)
            result.update(status='COMPLETE',reviews=reviews,hard_report=hard,metrics=case_metrics(reviews,hard['passed']),director_packet=packet,runtime_document=doc)
        except Exception as error:
            # 超时、缺评、Schema失败明确错误；不补假分，不用部分样本凑平均。
            result['error']=str(error);result['hard_report']={'passed':False,'errors':[str(error)]}
        write(self.workdir/'cases'/(cid+'.json'),result,exclusive=True)
        return result
    def _hard(self,doc):return hard_evidence(doc)
