"""真实人工反馈才进入正式 Corpus；追加记录保留原方案，不自动修改 Skill。"""
from copy import deepcopy
import json
import re
from pathlib import Path
from uuid import uuid4
from agent_core.qc import fingerprint
from agent_core.project_store import now
from .review import current, rubric
from .storage import atomic_write, identifier, locked, validate


class FailureCorpus:
    def __init__(self,root):self.root=Path(root)
    def _path(self,failure_id):return self.root/'records'/(identifier(failure_id)+'.jsonl')
    def events(self,failure_id):
        path=self._path(failure_id)
        result=[]; previous=None
        for line in path.read_text(encoding='utf-8').splitlines():
            event=json.loads(line); body={k:v for k,v in event.items() if k not in {'previous_hash','event_hash'}}
            validate('failure_event',body)
            if event['previous_hash']!=previous or event['event_hash']!=fingerprint({'body':body,'previous_hash':previous}):
                raise ValueError('失败案例追加记录被改动或截断链路不连续')
            result.append(event);previous=event['event_hash']
        anchor=json.loads(path.with_suffix('.head.json').read_text(encoding='utf-8'))
        if anchor!={'event_count':len(result),'last_hash':previous,'file_sha256':fingerprint(path.read_text(encoding='utf-8'))}:
            raise ValueError('失败记录被截断或追加锚点不匹配')
        return result
    def _append(self,failure_id,event,actor,kind,payload,new=False):
        if kind not in {'HUMAN','SYNTHETIC_TEST'} or not isinstance(actor,str) or not actor.strip():
            raise ValueError('正式反馈必须记录人工来源；测试只能使用 SYNTHETIC_TEST')
        path=self._path(failure_id)
        with locked(path):
            if new and path.exists():raise ValueError('失败 ID 已存在，不能覆盖')
            if not new and not path.exists():raise ValueError('失败案例不存在')
            history=[] if new else self.events(failure_id)
            if history and kind!=history[0]['actor_kind']:
                raise ValueError('不能把合成测试反馈转写为真实人工失败')
            body={'event_id':'event_'+uuid4().hex,'failure_id':failure_id,'event':event,'at':now(),'actor':actor,'actor_kind':kind,'payload':deepcopy(payload)}
            validate('failure_event',body)
            previous=history[-1]['event_hash'] if history else None
            item={**body,'previous_hash':previous,'event_hash':fingerprint({'body':body,'previous_hash':previous})}
            # 在锁内原子写入“旧内容+新事件”，保留每一次反馈/修改/修订，不原地覆盖原方案。
            text=path.read_text(encoding='utf-8') if path.exists() else ''
            import os,tempfile
            temporary=None
            try:
                with tempfile.NamedTemporaryFile('w',encoding='utf-8',dir=path.parent,delete=False) as file:
                    temporary=Path(file.name);file.write(text+json.dumps(item,ensure_ascii=False,allow_nan=False)+'\n');file.flush();os.fsync(file.fileno())
                os.replace(temporary,path)
                atomic_write(path.with_suffix('.head.json'),{'event_count':len(history)+1,'last_hash':item['event_hash'],'file_sha256':fingerprint(path.read_text(encoding='utf-8'))})
            finally:
                if temporary and temporary.exists():temporary.unlink()
        return item
    def report(self,doc,case_id,criterion_ids,feedback,actor,kind='HUMAN',feedback_ref=None):
        segment=current(doc)
        mapping={item['id']:item for item in rubric()['items']}
        if not criterion_ids or len(criterion_ids)!=len(set(criterion_ids)) or any(i not in mapping for i in criterion_ids):
            raise ValueError('问题类型必须来自评测表，且唯一')
        if not isinstance(feedback,str) or not feedback.strip():raise ValueError('必须保留实际人工反馈原话')
        failure_id='failure_'+uuid4().hex
        modules=sorted({source for i in criterion_ids for source in mapping[i]['sources']})
        payload={'case_id':case_id,'project_id':doc['state']['project_id'],'segment_id':segment['segment_id'],'input_scene':segment['script_span'],'full_script':doc['script'],'original_plan':deepcopy(segment['director_plan']),'original_plan_hash':fingerprint(segment['director_plan']),'original_plan_revision':segment['plan_revision'],'original_qc':deepcopy(segment['qc_report']),'criterion_ids':criterion_ids,'corresponding_modules':modules,'human_feedback':feedback,'feedback_ref':feedback_ref,'human_change':None,'revised_plan':None,'needs_general_rule':'UNDECIDED'}
        self._append(failure_id,'HUMAN_ISSUE_REPORTED',actor,kind,payload,new=True)
        return failure_id
    def manual_change(self,failure_id,text,actor,kind='HUMAN',needs_general_rule='UNDECIDED'):
        if not isinstance(text,str) or not text.strip() or needs_general_rule not in {'YES','NO','UNDECIDED'}:
            raise ValueError('人工修改不能为空；是否形成通用规则须明确记录')
        return self._append(failure_id,'HUMAN_CHANGE_RECORDED',actor,kind,{'human_change':text,'needs_general_rule':needs_general_rule})
    def attach_revision(self,failure_id,doc,actor,kind='HUMAN'):
        history=self.events(failure_id); original=history[0]['payload'];segment=current(doc)
        linked=any(h.get('action')=='phase15_revision_of' and h.get('failure_id')==failure_id and h.get('original_project_id')==original['project_id'] and h.get('original_plan_hash')==original['original_plan_hash'] and h.get('no_approval_replayed') is True for h in doc['history'])
        if (doc['state']['project_id']!=original['project_id'] and not linked) or segment['segment_id']!=original['segment_id'] or (not linked and segment['plan_revision']<=original['original_plan_revision']) or fingerprint(segment['director_plan'])==original['original_plan_hash']:
            raise ValueError('修订须属于同一失败段或有明确来源的独立复评项目，且真实修改过方案')
        substantive=lambda p:fingerprint({k:v for k,v in p.items() if k not in {'qc_passed','qc_review'}})
        if substantive(segment['director_plan'])==substantive(original['original_plan']):
            raise ValueError('只改变 QC 标记或自审记录不算真实导演修订')
        if not any(e['event']=='HUMAN_CHANGE_RECORDED' for e in history):raise ValueError('须先记录具体人工修改，再关联修订')
        return self._append(failure_id,'REVISION_ATTACHED',actor,kind,{'revised_project_id':doc['state']['project_id'],'revised_plan':deepcopy(segment['director_plan']),'plan_revision':segment['plan_revision'],'plan_hash':fingerprint(segment['director_plan']),'qc_report':deepcopy(segment['qc_report']),'confirmation_required':True})
    def summary(self,failure_id):
        history=self.events(failure_id); original=deepcopy(history[0]['payload'])
        for event in history[1:]:
            if event['event']=='HUMAN_CHANGE_RECORDED':original.update(event['payload'])
            if event['event']=='REVISION_ATTACHED':original.update(event['payload'])
        return {'failure_id':failure_id,'origin':history[0]['actor_kind'],'status':'REVISED_PENDING_REVIEW' if original['revised_plan'] else 'OPEN','record':original,'event_count':len(history)}
    def list_real(self):
        return [self.summary(p.stem) for p in sorted((self.root/'records').glob('*.jsonl')) if self.events(p.stem)[0]['actor_kind']=='HUMAN']
    def propose_rule(self,candidate,actor,kind='HUMAN'):
        validate('rule_candidate',candidate)
        if re.search(r'(每段|每个镜头|所有段).{0,12}(必须|至少).{0,12}(POV|荷兰|极端)|(必须|至少).{0,8}每段.{0,8}(POV|荷兰|极端)',candidate['hypothesis'],re.I):
            raise ValueError('候选规则不能形成固定镜头技巧配额')
        summaries=[self.summary(failure_id) for failure_id in candidate['failure_ids']]
        if any(s['record']['needs_general_rule']!='YES' for s in summaries):raise ValueError('须先由人工明确标记需要研究通用规则；未决定不自动推广')
        if kind=='HUMAN' and any(s['origin']!='HUMAN' for s in summaries):raise ValueError('不能用合成反馈冒充真实失败依据')
        known_modules={source for s in summaries for source in s['record']['corresponding_modules']}
        if any(module not in known_modules for module in candidate['target_modules']):raise ValueError('目标模块须来自失败案例的可追溯映射')
        if candidate['status']!='PROPOSED':raise ValueError('新规则只能先成为提案，不能跳到通用规则或 Skill 安装')
        path=self.root/'rule_candidates'/(identifier(candidate['candidate_id'])+'.json')
        with locked(path):
            if path.exists():raise ValueError('候选提案已存在，不能覆盖')
            atomic_write(path,candidate)
        for failure_id in candidate['failure_ids']:
            self._append(failure_id,'RULE_CANDIDATE_CREATED',actor,kind,{'candidate_id':candidate['candidate_id'],'core_rule_modified':False})
        return path
