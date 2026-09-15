"""候选规则复验证只追加证据，不安装 Skill，不修改原导演模块。"""
import json
from pathlib import Path
from uuid import uuid4
from agent_core.qc import fingerprint
from agent_core.project_store import now
from .review import validate_review
from .storage import atomic_write,identifier


def record_validation(session,candidate_id,review_files,actor,counterexample_notes):
    if not actor.strip() or not counterexample_notes.strip():raise ValueError('复验证需要人工负责人和反例判断')
    path=session.corpus.root/'rule_candidates'/(identifier(candidate_id)+'.json')
    candidate=json.loads(path.read_text(encoding='utf-8'))
    evidence=[]
    for name in review_files:
        review_path=Path(name);review=json.loads(review_path.read_text(encoding='utf-8'))
        doc=session.store.load(review['project_id']);validate_review(review,doc)
        if review['reviewer_kind']!='HUMAN' or review['verdict']=='PENDING' or any(c['status']=='UNREVIEWED' for c in review['checks']):
            raise ValueError('规则复验证不能用自评、合成分数或未完成评审充数')
        metadata=json.loads((session.root/'sessions'/(review['case_id']+'.json')).read_text(encoding='utf-8'))
        if metadata['origin']!='REAL_CANDIDATE':raise ValueError('临时合成工作流不能当作真实规则稳定性证据')
        evidence.append({'case_id':review['case_id'],'review_id':review['review_id'],'stage':review['stage'],'verdict':review['verdict'],'path':str(review_path.resolve()),'review_hash':fingerprint(review)})
    required=set(candidate['validation_case_ids']);covered={r['case_id'] for r in evidence}
    complete=required<=covered and all(r['verdict'] in {'ACCEPTABLE','EXCELLENT'} for r in evidence)
    video_cases={r['case_id'] for r in evidence if r['stage']=='GENERATED_VIDEO'}
    round={'round_id':'validation_'+uuid4().hex,'candidate_id':candidate_id,'at':now(),'human_actor':actor,'counterexample_notes':counterexample_notes,'review_evidence':evidence,'missing_case_ids':sorted(required-covered),'status':'READY_FOR_HUMAN_DECISION' if complete else 'VALIDATING','evidence_level':'VIDEO_ACROSS_REQUIRED_CASES' if required<=video_cases else 'PLAN_OR_PARTIAL_VIDEO_ONLY','skill_modified':False,'core_modules_modified':False,'automatic_promotion':False,'traditional_animation_equivalence_claim':'UNPROVEN'}
    output=session.corpus.root/'rule_candidates'/'validation_rounds'/(round['round_id']+'.json')
    atomic_write(output,round)
    return output
