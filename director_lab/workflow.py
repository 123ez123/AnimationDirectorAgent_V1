"""执行层：分阶段预算、真实耗时与可恢复检查点；艺术规则保持原样。"""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean
import json
import ast
import subprocess
import sys
import threading
import time
from .common import ROOT,JUDGES,read,write,digest,validate,stamp
from .contracts import role_instruction,role_schema,clean_packet,validate_judgment,judge_policy_hash
from .gates import case_metrics,release_gate
from .hard_rules import hard_evidence
from .executor import ExecutionTimeout,ProcessExecutionError,OutputSchemaError,AuthenticationError,IsolationError,OutputLimitError

STAGES=('SCRIPT_ANALYSIS','ASSET_GATE','SEGMENTATION','DIRECTOR_PLAN','QC','PERFORMANCE_JUDGE','CINEMATOGRAPHY_JUDGE','HUMAN_FEEL_JUDGE','AGGREGATION')

# 这是 Judge 的“JSON 引用写法”说明，不是评分规则、分数门槛或导演规范。
# 真实调用曾出现评审意见本身合理，但把 qc_report、时长等元数据当作证据，
# 被既有 validate_judgment 合同拒绝。把合同随请求给出，避免同一无效回复反复重试。
JUDGE_OUTPUT_CONTRACT=(
    '输出前按既有 JSON 合同自检：evidence、hard_evidence 和 failures 的 refs 必须是存在的 '
    'JSONPointer，且只可指向 /segments/<序号>/director_plan/performance、shots、timing、continuity 或 subtext 及其子字段。'
    '六个评分维度必须各有至少一条上述实际导演方案证据。三项 hard_evidence（story_integrity、motivated_camera、'
    'no_technique_quotas）每项至少包含一条上述实际方案证据；story_integrity 可以额外引用 /script，但不能只引用它。'
    '不得引用 qc_review、qc_report、qc_passed、director_reason、user_decisions、角色身份、段落时长或其它元数据。'
    '这只规定可验证的引用格式，不改变你的独立评分标准、评分结论或失败分类。'
)
JUDGE_STAGE=dict(zip(JUDGES,STAGES[5:8]))

class CoreValidationError(ValueError):pass
class QualityRejected(ValueError):pass
class StageFailure(RuntimeError):
    def __init__(self,stage,kind,message,exhausted=False):
        self.stage,self.kind,self.exhausted=stage,kind,exhausted
        super().__init__(message)

def error_kind(error):
    if isinstance(error,(ExecutionTimeout,subprocess.TimeoutExpired)):return 'INFRA_TIMEOUT'
    if isinstance(error,(ProcessExecutionError,OutputSchemaError,AuthenticationError,OutputLimitError,CoreValidationError)):return 'MODEL_ERROR'
    if isinstance(error,QualityRejected):return 'QUALITY_FAIL'
    return 'HARNESS_ERROR'

class BudgetExecutor:
    def __init__(self,executor,limit):
        self.executor=executor;self.limit=limit;self.count=0;self._lock=threading.Lock()
    def _reserve(self):
        with self._lock:
            if self.count>=self.limit:raise ValueError('本轮模型调用预算已到，不能用假结果继续')
            self.count+=1
    def call(self,*args,**kwargs):
        self._reserve()
        if args and args[0]=='test_screenwriter' and hasattr(self.executor,'call_stage'):
            return self.executor.call_stage(*args,stage='SCREENWRITING',timeout_sec=read(ROOT/'execution_config.json')['stage_timeouts_sec']['SCREENWRITING'])
        return self.executor.call(*args,**kwargs)
    def call_stage(self,*args,stage,timeout_sec):
        self._reserve()
        if hasattr(self.executor,'call_stage'):return self.executor.call_stage(*args,stage=stage,timeout_sec=timeout_sec)
        return self.executor.call(*args)

def core_material(snapshot,stage=None):
    # 不截断模块。按当前阶段加载原文；plan保留所有表演、摄影、人味、连续性/QC规范。
    prefixes={'prepare':('01','02','10','11'),'map':('01','02','03','06','10'),'plan':('02','04','05','06','07','09','10','11')}
    modules=[p for p in sorted((snapshot/'modules').glob('*.md')) if stage not in prefixes or p.name[:2] in prefixes[stage]]
    files=['AGENT.md']+[str(p.relative_to(snapshot)) for p in modules]+['config/defaults.json']
    if stage in (None,'plan'):files+=['config/qc_rules.json','prompts/director_plan_template.md']
    material={name:(snapshot/name).read_text(encoding='utf-8') for name in files}
    if stage=='plan':
        # 原连续性合同要求逐字回放状态，而非语义相似的摘要。
        # 只附实际冻结核心中的两个相关函数原文，避免注入完整测试框架。
        source=(snapshot/'agent_core/validators.py').read_text(encoding='utf-8')
        functions=[ast.get_source_segment(source,node) for node in ast.parse(source).body if isinstance(node,ast.FunctionDef) and node.name in ('flatten','validate_continuity')]
        if len(functions)!=2:raise ValueError('冻结连续性输出合同函数缺失')
        material['agent_core/validators.py::flatten,validate_continuity']='\n\n'.join(functions)
        # Schema的动态角色键还有原核心的集合一致性/对白姓名约束；同样只附原文。
        qc_source=(snapshot/'agent_core/qc.py').read_text(encoding='utf-8')
        plan_contract=[ast.get_source_segment(qc_source,node) for node in ast.parse(qc_source).body if isinstance(node,ast.FunctionDef) and node.name=='validate_plan']
        if len(plan_contract)!=1:raise ValueError('冻结导演方案硬合同函数缺失')
        material['agent_core/qc.py::validate_plan']=plan_contract[0]
        runtime_source=(snapshot/'agent_core/runtime.py').read_text(encoding='utf-8')
        approve=next((ast.get_source_segment(runtime_source,n) for n in ast.walk(ast.parse(runtime_source)) if isinstance(n,ast.FunctionDef) and n.name=='approve'),None)
        if approve is None:raise ValueError('冻结人工确认门禁合同缺失')
        material['agent_core/runtime.py::approve']=approve
    return material

def public_scorecard():
    card=read(ROOT/'scorecard.json')
    return {k:card[k] for k in ('dimensions','score_scale','ai_smell_scale','evidence_policy','scoring_principles') if k in card}

class FrozenWorkflow:
    def __init__(self,snapshot,workdir,executor,config,identity,execution_config=None):
        self.snapshot=Path(snapshot).resolve();self.workdir=Path(workdir).resolve();self.executor=executor;self.config=config;self.identity=identity
        self.execution=execution_config or read(ROOT/'execution_config.json')
        if not 0<=self.execution['infra_retries_max']<=2:raise ValueError('基础设施自动重试不能超过2次')
        self._lock=threading.RLock()
    def _persist(self):
        with self._lock:write(self.cp_path,self.cp)
    def _core(self,cid,action,**kwargs):
        request={'action':action,'project_id':'lab_'+cid,**kwargs}
        timeout=self.execution['stage_timeouts_sec']['QC' if action=='qc' else 'ASSET_GATE']
        result=subprocess.run([sys.executable,str(ROOT/'frozen_worker.py'),str(self.snapshot),str(self.workdir/'runtime')],input=json.dumps(request,ensure_ascii=False),text=True,capture_output=True,cwd=self.snapshot,timeout=timeout)
        # 保存每次冻结核心的实际返回；只在宿主私有日志中，不注入导演/Judge。
        folder=self.workdir/'core_logs'/cid;folder.mkdir(parents=True,exist_ok=True)
        key=str(time.time_ns());(folder/(key+'.stderr.txt')).write_text(result.stderr)
        if result.returncode:
            last=result.stderr.strip().splitlines()[-1] if result.stderr.strip() else '核心进程无错误说明'
            if 'ValueError:' in result.stderr or 'jsonschema.exceptions.ValidationError:' in result.stderr:raise CoreValidationError('冻结运行时拒绝：'+last)
            raise RuntimeError('冻结运行时执行异常：'+last)
        return json.loads(result.stdout)['doc']
    def _stage(self,stage,key,fn,model=False):
        limit=self.execution['infra_retries_max']
        while True:
            with self._lock:
                failures=self.cp['infra_failures'].get(key,0)
                if failures>limit:raise StageFailure(stage,self.cp['last_failures'][key],'阶段基础设施重试已耗尽',True)
                attempt=self.cp['attempts'].get(key,0)+1;self.cp['attempts'][key]=attempt
                event={'stage':stage,'key':key,'attempt':attempt,'retry_index':failures,'started_at':stamp(),'timeout_sec':self.execution['stage_timeouts_sec'][stage] if model or stage in ('QC','ASSET_GATE','AGGREGATION') else self.execution['stage_timeouts_sec']['ASSET_GATE'],'status':'STARTED','duration_sec':None}
                self.cp['events'].append(event);self._persist()
            print(json.dumps({'case_id':self.cid,'stage':stage,'key':key,'attempt':attempt,'retry_index':failures,'status':'STARTED'},ensure_ascii=False),flush=True)
            start=time.monotonic()
            try:value=fn()
            except Exception as error:
                kind=error_kind(error)
                # 模型进程/传输失败可以重试；原QC的艺术否决不能当基础设施重试。
                retryable=kind=='INFRA_TIMEOUT' or (model and kind=='MODEL_ERROR')
                with self._lock:
                    event.update(status='ERROR',duration_sec=time.monotonic()-start,finished_at=stamp(),error_kind=kind,error=str(error))
                    if retryable:
                        self.cp['infra_failures'][key]=failures+1;self.cp['last_failures'][key]=kind
                    self._persist()
                print(json.dumps({'case_id':self.cid,'stage':stage,'status':'ERROR','error_kind':kind,'duration_sec':event['duration_sec']},ensure_ascii=False),flush=True)
                if retryable and failures<limit:continue
                raise StageFailure(stage,kind,str(error),retryable) from error
            with self._lock:
                event.update(status='COMPLETE',duration_sec=time.monotonic()-start,finished_at=stamp());self._persist()
            print(json.dumps({'case_id':self.cid,'stage':stage,'status':'COMPLETE','duration_sec':event['duration_sec']},ensure_ascii=False),flush=True)
            return value
    def _model(self,role,payload,instruction,schema,stage,key,validator=None):
        with self._lock:cached=self.cp['outputs'].get(key)
        if cached:
            path=self.workdir/cached['file']
            if digest(path.read_bytes())!=cached['sha256']:raise ValueError('已完成模型输出被改写')
            self._reused(stage,key);return read(path)
        def invoke():
            if hasattr(self.executor,'call_stage'):response=self.executor.call_stage(role,payload,instruction,schema,stage=stage,timeout_sec=self.execution['stage_timeouts_sec'][stage])
            else:response=self.executor.call(role,payload,instruction,schema)
            try:
                from jsonschema import Draft202012Validator
                Draft202012Validator(schema).validate(response)
                if validator is not None:validator(response)
            except Exception as error:
                write(self.workdir/'invalid_model_outputs'/self.cid/(key.replace(':','_')+'_'+str(time.time_ns())+'.json'),response)
                raise OutputSchemaError('模型响应不满足原输出合同：'+str(error)) from error
            path=self.workdir/'stage_outputs'/self.cid/(key.replace(':','_')+'.json');write(path,response)
            with self._lock:self.cp['outputs'][key]={'file':str(path.relative_to(self.workdir)),'sha256':digest(path.read_bytes())};self._persist()
            return response
        return self._stage(stage,key,invoke,model=True)
    def _reused(self,stage,key):
        with self._lock:
            self.cp['events'].append({'stage':stage,'key':key,'status':'REUSED_CHECKPOINT','duration_sec':0.0,'historical_duration_unknown':not any(e['stage']==stage and e['status']=='COMPLETE' for e in self.cp['events']),'at':stamp()});self._persist()
    def _director(self,payload,stage,key):
        task_stage={'prepare':'SCRIPT_ANALYSIS','map':'SEGMENTATION','plan':'DIRECTOR_PLAN'}[stage]
        materials=core_material(self.snapshot,stage)
        manifest={'stage':task_stage,'key':key,'files':{name:{'bytes':len(t.encode()),'sha256':digest(t.encode())} for name,t in materials.items()},'payload_keys':sorted(payload),'script_bytes':len(payload.get('script','').encode()),'judge_materials_present':False,'framework_or_history_results_present':False}
        path=self.workdir/'context_manifests'/self.cid/(key.replace(':','_')+'.json');write(path,manifest)
        instruction=role_instruction('director_under_test')+'\n规范只来自本次冻结快照材料。当前任务阶段：'+stage
        return self._model('director_under_test',{'frozen_director_materials':materials,**payload},instruction,role_schema('director_under_test',stage),task_stage,key)
    def _initialize_case(self,case):
        from .versions import file_manifest
        self.cid=case['case_id'];self.cp_path=self.workdir/'checkpoints'/(self.cid+'.json')
        binding={'case_hash':digest(case),'snapshot_hash':digest(file_manifest(self.snapshot)),'judge_policy_hash':judge_policy_hash(),'executor_identity':self.identity,'director_instruction_hash':digest(role_instruction('director_under_test'))}
        if self.cp_path.exists():
            self.cp=read(self.cp_path)
            if self.cp['binding']!=binding:raise ValueError('检查点输入、冻结导演或Judge/执行器合同改变，禁止混用')
            # 上次宿主进程中断也消费已启动调用的预算，不能靠resume无限调用。
            for event in self.cp['events']:
                if event['status']=='STARTED':
                    event.update(status='ERROR',error_kind='INFRA_TIMEOUT',error='上次进程中断：无法确认该调用完成',duration_sec=None)
                    key=event['key'];self.cp['infra_failures'][key]=self.cp['infra_failures'].get(key,0)+1;self.cp['last_failures'][key]='INFRA_TIMEOUT'
        else:self.cp={'format_version':2,'binding':binding,'events':[],'outputs':{},'attempts':{},'infra_failures':{},'last_failures':{},'quality_revisions':{}}
        self.cp['execution_policy']=self.execution;self._persist()
    def _timing_summary(self):
        out={}
        for stage in STAGES:
            events=[e for e in self.cp['events'] if e['stage']==stage]
            out[stage]={'duration_sec':sum(e['duration_sec'] or 0 for e in events),'attempts':sum(e['status']!='REUSED_CHECKPOINT' for e in events),'retry_count':sum(e.get('retry_index',0)>0 for e in events),'checkpoint_reused':any(e['status']=='REUSED_CHECKPOINT' for e in events),'historical_duration_unknown':any(e.get('historical_duration_unknown') for e in events),'events':events}
        return out
    def run_case(self,case):
        cid=case['case_id'];result={'case':case,'input_hash':digest(case),'judge_policy_hash':judge_policy_hash(),'executor_identity':self.identity,'status':'ERROR','outcome':None,'metrics':None,'reviews':{},'workflow_mode':'SYNTHETIC_BENCHMARK_ONLY'}
        started=time.monotonic()
        try:
            self._initialize_case(case)
            if case['assets_policy']!='NO_EXTERNAL_ASSETS_SYNTHETIC':raise ValueError('自动夹具只接收无外部资产的独立测试世界')
            path=self.workdir/'runtime'/('lab_'+cid+'.json')
            if path.exists():
                doc=self._core(cid,'doc')
                if doc['script']!=case['script'] or doc['state']['max_duration_sec']!=case['profile']:raise ValueError('运行时输入与恢复案例不一致')
            else:doc=self._stage('SCRIPT_ANALYSIS','SCRIPT_ANALYSIS:create',lambda:self._core(cid,'create',script=case['script'],profile=case['profile']))
            state=doc['state']['state']
            if state in ('DIRECTOR_UNDERSTANDING','REQUEST_PROJECT_ASSETS','PROJECT_ASSET_DECISION','REVIEW_PROJECT_ASSETS'):
                prep=self._director({'script':case['script'],'profile':case['profile'],'task':'只做完整剧本理解和待确认资产列表；此时禁止拆段、拍摄方案与Prompt。'},'prepare','SCRIPT_ANALYSIS:prepare')
                validate('preparation',prep);doc=self._stage('ASSET_GATE','ASSET_GATE:project',lambda:self._core(cid,'prepare',**prep))
            else:self._reused('SCRIPT_ANALYSIS','SCRIPT_ANALYSIS:prepared');self._reused('ASSET_GATE','ASSET_GATE:project')
            if doc['state']['state']=='SEGMENT_SCRIPT':
                map_payload={'script':case['script'],'understanding':doc['understanding'],'asset_manifest':doc['assets'],'profile':case['profile'],'task':'项目资产门已完成；仅按戏剧Beat和配置时长提交段落地图，不交逐镜方案。start_content和end_content必须逐字摘取原剧本连续原文，不能改写或概述。'}
                for map_attempt in range(self.config['generation']['qc_retries_max']+1):
                    mapping=self._director(map_payload,'map','SEGMENTATION:map:'+str(map_attempt))
                    try:
                        validate('mapping',mapping)
                        if len(mapping['mapping'])>self.config['generation']['segments_max']:raise CoreValidationError('段数超本轮预算，不能只评首段')
                        doc=self._stage('SEGMENTATION','SEGMENTATION:validate:'+str(map_attempt),lambda:self._core(cid,'map',mapping=mapping['mapping']));break
                    except (CoreValidationError,StageFailure) as error:
                        if isinstance(error,StageFailure) and not isinstance(error.__cause__,CoreValidationError):raise
                        if map_attempt==self.config['generation']['qc_retries_max']:raise
                        map_payload.update(rejected_mapping=mapping,own_validation_error=str(error))
            else:self._reused('SEGMENTATION','SEGMENTATION:mapped')
            while doc['state']['state']!='PROJECT_COMPLETE':
                current=doc['segments'][doc['state']['current_segment']-1];sid=current['segment_id'];state=doc['state']['state']
                if state=='CHECK_SEGMENT_ASSETS':doc=self._stage('ASSET_GATE','ASSET_GATE:'+sid,lambda:self._core(cid,'check_assets'));continue
                pending=state=='WAIT_USER_APPROVAL' and bool(current['director_plan']['user_decisions'])
                if pending:
                    # 原确认门禁明确拒绝任何未解决问题。只能要求模型按原合同修订，
                    # 不能由宿主删除问题或冒充人工答复；沿用原有限自修正预算。
                    with self._lock:
                        handled=self.cp.setdefault('pending_decision_revisions',{})
                        if handled.get(sid)!=current['plan_revision']:
                            self.cp['quality_revisions'][sid]=self.cp['quality_revisions'].get(sid,0)+1
                            handled[sid]=current['plan_revision']
                            self.cp.setdefault('own_errors',{})[sid]='原approve拒绝：user_decisions还有未解决问题。常规方案确认由独立门禁处理；仅可根据已确定事实修正文案，不得擅自消除真正待用户决定的问题。'
                            self._persist()
                if pending or (state=='DIRECTOR_PLAN' and not (current['director_plan'] and current['qc_report'] is None)):
                    revision=self.cp['quality_revisions'].get(sid,0)
                    if revision>self.config['generation']['qc_retries_max']:
                        # 有效方案的艺术QC否决与未取得有效模型输出必须分开。
                        # 原硬合同一直被模型违反时，不能把它冒充有效艺术失败。
                        if self.cp.get('own_errors',{}).get(sid):raise StageFailure('DIRECTOR_PLAN','MODEL_ERROR','当前段原输出硬合同有限自修正后仍未通过')
                        raise QualityRejected('当前段原QC有限自修正后仍未通过')
                    previous=doc['segments'][doc['state']['current_segment']-2]['director_plan']['continuity']['end'] if doc['state']['current_segment']>1 else None
                    payload={'script':doc['script'],'understanding':doc['understanding'],'current_segment':{k:current[k] for k in ('segment_id','estimated_duration_sec','dramatic_goal','emotion_curve','script_span','required_assets')},'assets':current['asset_snapshot'],'previous_end':previous,'own_qc_report':current['qc_report'],'task':'只设计当前段；qc_passed必须false；逐项原QC作者自审。不看Judge标准，不提前设计未来段或输出最终Prompt。'}
                    # 这些字段在原冻结核心中已锁定。这里只明确传输合同，不改导演规则，
                    # 更不能在模型返回后偷偷改字段来让方案通过硬校验。
                    payload['task']+=' segment_id、dramatic_goal、emotion_curve必须逐字沿用current_segment原值，不能重新概述。'
                    payload['task']+=' performance、subtext、continuity.start/end.characters的角色键集合必须完全一致，audio.dialogue的姓名标签也必须使用同一角色键；subtext不能额外加入非角色键。详见所附冻结validate_plan原文。'
                    payload['task']+=' user_decisions只列尚未解决的实质问题；普通的本版本确认请求由WAIT_USER_APPROVAL门禁单独处理，不能重复写成待解决问题。无额外未决问题时输出[]，但不得自行删除真正未决问题。'
                    if self.cp.get('own_errors',{}).get(sid):
                        payload['own_validation_error']=self.cp['own_errors'][sid].strip().splitlines()[-1]
                        # 仅供原工作流有限自修正使用；不提供Judge评分、其它案例或历史答案。
                        rejected=self.cp['outputs'].get('DIRECTOR_PLAN:'+sid+':'+str(revision-1))
                        if rejected:
                            path=self.workdir/rejected['file']
                            if digest(path.read_bytes())!=rejected['sha256']:raise ValueError('待自修正的当前段输出被改写')
                            payload['rejected_current_plan']=read(path)
                    p=self._director(payload,'plan','DIRECTOR_PLAN:'+sid+':'+str(revision))
                    try:doc=self._stage('DIRECTOR_PLAN','DIRECTOR_PLAN:submit:'+sid+':'+str(revision),lambda:self._core(cid,'submit_plan',plan=p,reason='正常导演原QC/原硬校验自我修正' if current['director_plan'] else None))
                    except StageFailure as error:
                        if not isinstance(error.__cause__,CoreValidationError):raise
                        with self._lock:self.cp['quality_revisions'][sid]=revision+1;self.cp.setdefault('own_errors',{})[sid]=str(error);self._persist()
                        continue
                    with self._lock:self.cp.setdefault('own_errors',{}).pop(sid,None);self._persist()
                current=doc['segments'][doc['state']['current_segment']-1]
                if doc['state']['state']=='DIRECTOR_PLAN' and current['director_plan'] and current['qc_report'] is None:
                    doc=self._stage('QC','QC:'+sid+':'+str(current['plan_revision']),lambda:self._core(cid,'qc'))
                    if doc['state']['state']=='DIRECTOR_PLAN':
                        with self._lock:self.cp['quality_revisions'][sid]=self.cp['quality_revisions'].get(sid,0)+1;self._persist()
                        continue
                if doc['state']['state'] in ('WAIT_USER_APPROVAL','GENERATE_SEEDANCE_PROMPT','SEGMENT_COMPLETE'):
                    current=doc['segments'][doc['state']['current_segment']-1]
                    if doc['state']['state']=='WAIT_USER_APPROVAL' and current['director_plan']['user_decisions']:continue
                    receipt={'origin':'SYNTHETIC_BENCHMARK_FIXTURE','scope':'THIS_LAB_SEGMENT_ONLY','segment_id':sid,'plan_hash':digest(current['director_plan']),'not_human_approval':True}
                    rp=self.workdir/'synthetic_receipts'/cid/(sid+'.v'+str(current['plan_revision'])+'.json')
                    if rp.exists():
                        if read(rp)!=receipt:raise ValueError('合成确认收据与当前方案不一致')
                    else:write(rp,receipt,exclusive=True)
                    doc=self._stage('ASSET_GATE','ASSET_GATE:advance:'+sid,lambda:self._core(cid,'advance',workflow_mode='SYNTHETIC_BENCHMARK_ONLY'))
                elif doc['state']['state']!='DIRECTOR_PLAN':raise ValueError('原状态链不能继续：'+doc['state']['state'])
            packet=clean_packet(doc);write(self.workdir/'director_packets'/(cid+'.json'),packet)
            payload={
                'director_packet':packet,
                'scorecard':public_scorecard(),
                'failure_taxonomy':read(ROOT/'taxonomy.json'),
                'judge_output_contract':JUDGE_OUTPUT_CONTRACT,
                'task':'独立初评完整剧本与全部段；JSONPointer相对于director_packet根，初评不可协商。'
            }
            def judge(role):
                response=self._model(role,deepcopy(payload),role_instruction(role),role_schema(role),JUDGE_STAGE[role],JUDGE_STAGE[role]+':review',validator=lambda r:validate_judgment(r,packet))
                rp=self.workdir/'sealed_initial_reviews'/cid/(role+'.json')
                if rp.exists():
                    if read(rp)!=response:raise ValueError('独立初评已封存，不允许覆盖')
                else:write(rp,response,exclusive=True)
                return role,validate_judgment(response,packet)
            with ThreadPoolExecutor(max_workers=3) as pool:
                futures={role:pool.submit(judge,role) for role in JUDGES};reviews={};errors=[]
                for role,f in futures.items():
                    try:_,reviews[role]=f.result()
                    except Exception as error:errors.append(error)
                result['reviews']=reviews
                if errors:raise errors[0]
            if result['judge_policy_hash']!=judge_policy_hash():raise ValueError('评审合同在执行中改变，本例作废')
            def aggregate():
                # 聚合是确定性本地进程，独立30秒预算；超时杀进程，不留后台评分线程。
                code="import json,sys;from director_lab.hard_rules import hard_evidence;from director_lab.gates import case_metrics;r=json.load(sys.stdin);h=hard_evidence(r['doc']);print(json.dumps({'hard':h,'metrics':case_metrics(r['reviews'],h['passed'])},ensure_ascii=False,allow_nan=False))"
                proc=subprocess.run([sys.executable,'-c',code],input=json.dumps({'doc':doc,'reviews':reviews},ensure_ascii=False),text=True,capture_output=True,cwd=ROOT.parent,timeout=self.execution['stage_timeouts_sec']['AGGREGATION'])
                if proc.returncode:raise ValueError('聚合执行失败：'+proc.stderr[-1000:])
                value=json.loads(proc.stdout);return value['hard'],value['metrics']
            hard,metrics=self._stage('AGGREGATION','AGGREGATION:complete',aggregate)
            result.update(status='COMPLETE',reviews=reviews,hard_report=hard,metrics=metrics,director_packet=packet,runtime_document=doc)
            result['outcome']='PASS' if release_gate({cid:result},[cid],self.config)['passed'] else 'QUALITY_FAIL'
        except Exception as error:
            kind=error.kind if isinstance(error,StageFailure) else error_kind(error)
            result.update(status='INFRA_FAIL' if isinstance(error,StageFailure) and error.exhausted else 'QUALITY_FAIL' if kind=='QUALITY_FAIL' else 'ERROR',outcome=kind,error=str(error),failed_stage=error.stage if isinstance(error,StageFailure) else 'QC' if isinstance(error,QualityRejected) else 'HARNESS')
            result['hard_report']={'passed':False,'errors':[str(error)]}
        result['elapsed_this_invocation_sec']=time.monotonic()-started
        if hasattr(self,'cp'):result['stage_timings']=self._timing_summary();result['retry_counts']={key:min(value,self.execution['infra_retries_max']) for key,value in self.cp['infra_failures'].items()};result['infra_failure_counts']=self.cp['infra_failures'];result['director_self_correction_counts']={sid:min(value,self.config['generation']['qc_retries_max']) for sid,value in self.cp['quality_revisions'].items()}
        path=self.workdir/'cases'/(cid+'.json')
        if path.exists():
            # 历次失败留档，最新结果可恢复更新；不是覆盖已封存Judge评价。
            write(self.workdir/'case_attempt_history'/cid/(str(time.time_ns())+'.json'),read(path),exclusive=True)
        write(path,result);return result
    def _hard(self,doc):return hard_evidence(doc)
