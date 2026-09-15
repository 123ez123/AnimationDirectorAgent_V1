"""把实战案例接到既有工作流：实际用户资产决定/方案确认绝不自动填入。"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from agent_core import DirectorRuntime, ProjectStore
from agent_core.project_store import now
from agent_core.qc import fingerprint
from agent_core.state_machine import State
from .analyzer import analyze
from .case_director import first_plan
from .failure_corpus import FailureCorpus
from .review import ReviewStore, make_review, render_review
from .storage import ROOT, atomic_write, identifier


class EvaluationSession:
    def __init__(self,root=ROOT/'runs',cases_root=ROOT/'cases'):
        self.root=Path(root).resolve();self.cases_root=Path(cases_root).resolve()
        self.store=ProjectStore(self.root/'runtime')
        self.reviews=ReviewStore(self.root/'reviews')
        corpus_root=ROOT/'failure_corpus' if self.root==(ROOT/'runs').resolve() else self.root/'failure_corpus'
        self.corpus=FailureCorpus(corpus_root)
    def case(self,case_id):
        directory=self.cases_root/identifier(case_id)
        metadata=json.loads((directory/'case.json').read_text(encoding='utf-8'))
        if metadata['case_id']!=case_id:raise ValueError('案例 ID 与目录不一致')
        return metadata
    def _load(self,case_id,name):
        return json.loads((self.cases_root/identifier(case_id)/(name+'.json')).read_text(encoding='utf-8'))
    def runtime(self,case_id):
        self.case(case_id)
        return DirectorRuntime(self.store,'eval_'+case_id)
    def prepare(self,case_id,origin='REAL_CANDIDATE'):
        if origin not in {'REAL_CANDIDATE','SYNTHETIC_TEST'}:raise ValueError('评测运行来源不合法')
        case=self.case(case_id)
        runtime=DirectorRuntime.create(self.store,'eval_'+case_id,case['profile'])
        runtime.load_script((self.cases_root/case_id/'script.txt').read_text(encoding='utf-8'))
        runtime.record_understanding(self._load(case_id,'understanding'))
        runtime.request_assets(self._load(case_id,'assets'))
        atomic_write(self.root/'sessions'/(case_id+'.json'),{'case_id':case_id,'origin':origin,'case_hash':fingerprint(case),'script_hash':fingerprint(self.store.load('eval_'+case_id)['script']),'at':now()})
        # 此处必须停止，不能因为作者没上传图就代替用户确认全部不存在。
        return runtime.status()
    def decide_missing(self,case_id,asset_ids,user_text,source_ref,origin='HUMAN'):
        if origin not in {'HUMAN','SYNTHETIC_TEST'} or not isinstance(source_ref,str) or not source_ref.strip():
            raise ValueError('资产决定必须记录实际用户消息来源；测试明确隔离为合成输入')
        session_meta=json.loads((self.root/'sessions'/(case_id+'.json')).read_text(encoding='utf-8'))
        if session_meta['origin']=='REAL_CANDIDATE' and origin!='HUMAN':
            raise ValueError('正式案例资产决定必须来自真实用户，不接受合成授权')
        runtime=self.runtime(case_id)
        known={a['asset_id'] for a in self.store.load('eval_'+case_id)['assets']['assets']}
        if not asset_ids or len(asset_ids)!=len(set(asset_ids)) or any(a not in known for a in asset_ids):
            raise ValueError('资产决定清单不能为空、重复或引用不存在的资产')
        for asset_id in asset_ids:
            constraints=self._constraints(case_id,asset_id)
            runtime.confirm_missing(asset_id,user_text,constraints)
        # 只记录资产来源，不把资产同意转换成导演方案同意。
        decisions=self.root/'asset_decisions'/(case_id+'_'+hashlib.sha256((source_ref+str(asset_ids)).encode()).hexdigest()[:16]+'.json')
        atomic_write(decisions,{'case_id':case_id,'asset_ids':asset_ids,'user_text':user_text,'source_ref':source_ref,'origin':origin,'at':now(),'scope':'ASSETS_ONLY'})
        return runtime.status()
    def _constraints(self,case_id,asset_id):
        case=self.case(case_id)
        if asset_id=='Blocking':return ['本轮无机位图；空间仅按当前方案明确文字与已确认场景约束，不能声称审阅图片。']
        if asset_id=='style':return ['商业动画风格：身份、比例和材质稳定；夸张来自真实情绪，不随机添加设计。']
        if asset_id==case['scene']:return [asset_id+'：按原剧本门、桌、通道与当前段空间锁定生成；人类可交互尺度；既定商业动画风格。']
        return [asset_id+'：仅按原剧本身份/功能生成；位置、所在手和尺度在当前段明确；保持既定商业动画风格，不新增角色或随意换装。']
    def after_asset_decisions(self,case_id):
        runtime=self.runtime(case_id)
        runtime.close_asset_decision();runtime.finish_asset_review();runtime.map_segments(self._load(case_id,'beats'))
        return runtime.check_segment_assets()
    def stage_first_plan(self,case_id):
        runtime=self.runtime(case_id);doc=self.store.load('eval_'+case_id)
        plan=first_plan(doc,self.case(case_id))
        runtime.submit_plan(plan)
        report=runtime.run_qc()
        if not report['passed']:
            self._write_results(case_id)
            return report
        self._write_results(case_id)
        return report
    def submit_plan(self,case_id,plan,user_change=None,self_reason=None):
        runtime=self.runtime(case_id);runtime.submit_plan(plan,user_change,self_reason)
        self._write_results(case_id,include_plan=False)
    def qc(self,case_id):
        report=self.runtime(case_id).run_qc();self._write_results(case_id);return report
    def _write_results(self,case_id,include_plan=True):
        runtime=self.runtime(case_id);doc=self.store.load('eval_'+case_id)
        if not doc['segments'] or not doc['segments'][doc['state']['current_segment']-1]['director_plan']:return
        segment=doc['segments'][doc['state']['current_segment']-1]
        directory=self.root/'artifacts'/case_id/f"{segment['segment_id']}_v{segment['plan_revision']}"
        directory.mkdir(parents=True,exist_ok=True)
        atomic_write(directory/'automatic_diagnostics.json',analyze(doc))
        if include_plan and segment['qc_report'] and segment['qc_report']['passed']:
            (directory/'director_plan.md').write_text(runtime.director_plan(),encoding='utf-8')
        if not segment['qc_report'] or not segment['qc_report']['passed']:return
        blank=make_review(doc,case_id)
        template_path=directory/'human_review_template.json'
        if not template_path.exists():
            atomic_write(template_path,blank)
            (directory/'human_review_table.md').write_text(render_review(blank),encoding='utf-8')
    def approve_current(self,case_id,user_text,revision,source_ref,origin='HUMAN'):
        if not isinstance(source_ref,str) or not source_ref.strip():raise ValueError('确认须记录实际用户消息来源')
        session=json.loads((self.root/'sessions'/(case_id+'.json')).read_text(encoding='utf-8'))
        if origin not in {'HUMAN','SYNTHETIC_TEST'} or (session['origin']=='REAL_CANDIDATE' and origin!='HUMAN'):
            raise ValueError('正式实战案例不能使用合成确认，须来自真实用户消息')
        runtime=self.runtime(case_id);runtime.approve(user_text,revision)
        approval=deepcopy(self.store.load('eval_'+case_id)['segments'][self.store.load('eval_'+case_id)['state']['current_segment']-1]['approval'])
        atomic_write(self.root/'user_confirmations'/(case_id+'_'+approval['plan_hash']+'.json'),{'case_id':case_id,'origin':origin,'source_ref':source_ref,'scope':'CURRENT_SEGMENT_ONLY','approval':approval})
        return runtime.status()
    def generate_current(self,case_id):
        runtime=self.runtime(case_id)
        output=runtime.generate_prompt()
        doc=self.store.load('eval_'+case_id);segment=doc['segments'][doc['state']['current_segment']-1]
        directory=self.root/'artifacts'/case_id/f"{segment['segment_id']}_v{segment['plan_revision']}"
        atomic_write(directory/'seedance_prompt.json',segment['final_prompt'])
        (directory/'seedance_prompt.md').write_text(output,encoding='utf-8')
        return output
    def save_human_review(self,review):
        case_id=review['case_id'];project_id=review['project_id']
        if project_id!='eval_'+case_id:
            link=json.loads((self.root/'revision_links'/(identifier(project_id)+'.json')).read_text(encoding='utf-8'))
            if link['case_id']!=case_id:raise ValueError('复评项目与原案例不一致')
        doc=self.store.load(project_id)
        saved=self.reviews.save(review,doc)
        issues=[c for c in review['checks'] if c['revision_request'].strip() or (c['status']=='SCORED' and c['score']<=2)]
        failure_id=None
        if review['reviewer_kind']=='HUMAN' and issues:
            feedback='\n'.join(c['criterion_id']+'：'+c['evidence']+('；人工修改：'+c['revision_request'] if c['revision_request'].strip() else '') for c in issues)
            failure_id=self.corpus.report(doc,case_id,[c['criterion_id'] for c in issues],feedback,review['reviewer'],feedback_ref=review['review_id'])
            changes='\n'.join(c['criterion_id']+'：'+c['revision_request'] for c in issues if c['revision_request'].strip())
            if changes:self.corpus.manual_change(failure_id,changes,review['reviewer'])
        return {'review_file':str(saved),'failure_id':failure_id,'auto_rewrite':False}
    def ledger(self,case_id):
        doc=self.store.load('eval_'+case_id)
        segments=[]
        for index,segment in enumerate(doc['segments'],1):
            stages={'script_understanding':doc['understanding'] is not None,'project_asset_review':any(h['action']=='finish_asset_review' for h in doc['history']),'beat_map':True,'segment_asset_check':segment['asset_gate_passed'],'director_plan':segment['director_plan'] is not None,'anti_ai_qc':bool(segment['qc_report'] and segment['qc_report']['passed']),'user_approval':segment['approval'] is not None,'seedance_prompt':segment['final_prompt'] is not None}
            segments.append({'segment_id':segment['segment_id'],'stages':stages,'workflow_complete':all(stages.values())})
        current_reviews=self.reviews.list_current(doc) if doc['segments'] and doc['segments'][doc['state']['current_segment']-1]['director_plan'] else []
        human=[r for r in current_reviews if r['reviewer_kind']=='HUMAN']
        completed_human=[r for r in human if r['verdict']!='PENDING' and all(c['status']!='UNREVIEWED' for c in r['checks'])]
        run_origin=json.loads((self.root/'sessions'/(case_id+'.json')).read_text(encoding='utf-8'))['origin']
        primary=self.runtime(case_id).status()['primary_action']
        pending=[a['asset_id'] for a in doc['assets']['assets'] if a['status']=='UNKNOWN' and a['critical']] if not doc['segments'] else self.runtime(case_id).status()['pending_assets']
        return {'case_id':case_id,'primary_action':primary,'pending_asset_ids':pending,'run_origin':run_origin,'state':doc['state']['state'],'current_segment':doc['state']['current_segment'],'segment_count':len(segments),'segments':segments,'case_workflow_complete':bool(segments) and all(s['workflow_complete'] for s in segments),'current_human_review_count':len(human),'completed_current_human_review_count':len(completed_human),'human_quality_verdict':completed_human[-1]['verdict'] if completed_human else 'UNREVIEWED','real_video_evaluated':any(r['stage']=='GENERATED_VIDEO' for r in completed_human),'claim':'工作流完成与导演质量通过分别记录；未有人评/画面，不宣称能力稳定。'}
