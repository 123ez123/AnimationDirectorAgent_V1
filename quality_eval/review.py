from copy import deepcopy
import hashlib
import json
from pathlib import Path
from uuid import uuid4
from agent_core.qc import fingerprint
from agent_core.project_store import now
from .media import verify_artifact
from .storage import ROOT, atomic_write, identifier, locked, validate


def rubric():
    return json.loads((ROOT/'rubric.json').read_text(encoding='utf-8'))


def current(doc):
    index=doc['state']['current_segment']
    if index is None or doc['segments'][index-1]['director_plan'] is None:
        raise ValueError('当前段还没有导演方案')
    return doc['segments'][index-1]


def make_review(doc,case_id,stage='DIRECTOR_PLAN',artifact_path=None):
    segment=current(doc)
    artifact_hash=None
    if stage!='DIRECTOR_PLAN':
        artifact_hash=verify_artifact(stage,artifact_path)
    review={'review_id':'review_'+uuid4().hex,'case_id':case_id,'project_id':doc['state']['project_id'],'segment_id':segment['segment_id'],'plan_revision':segment['plan_revision'],'plan_hash':fingerprint(segment['director_plan']),'stage':stage,'reviewer':None,'reviewer_kind':'UNASSIGNED','artifact_path':artifact_path,'artifact_sha256':artifact_hash,'checks':[{'criterion_id':item['id'],'status':'UNREVIEWED','score':None,'evidence':'','evidence_refs':[],'revision_request':''} for item in rubric()['items']],'verdict':'PENDING','created_at':now(),'notes':'书面方案评测与成片评测分开；未审阅不能默认通过。'}
    validate('review',review)
    return review


def resolve_pointer(value,pointer):
    if not pointer.startswith('/'):
        raise ValueError('证据引用须使用 JSON Pointer，例如 /shots/0/motivation')
    for key in pointer[1:].split('/'):
        key=key.replace('~1','/').replace('~0','~')
        value=value[int(key)] if isinstance(value,list) else value[key]
    return value


def validate_review(review,doc):
    validate('review',review)
    segment=current(doc)
    if review['project_id']!=doc['state']['project_id'] or review['segment_id']!=segment['segment_id'] or review['plan_revision']!=segment['plan_revision'] or review['plan_hash']!=fingerprint(segment['director_plan']):
        raise ValueError('评测绑定的是旧段或旧方案，须对当前方案重新审阅')
    required={item['id'] for item in rubric()['items']}
    ids=[check['criterion_id'] for check in review['checks']]
    if len(ids)!=len(required) or set(ids)!=required:
        raise ValueError('质量评测必须完整且逐项唯一，不能缺项或重复替代')
    for check in review['checks']:
        state=check['status']
        if state=='UNREVIEWED':
            if check['score'] is not None:
                raise ValueError('未审阅项不能填分数')
        else:
            if not check['evidence'].strip():
                raise ValueError('已评分或不适用项必须有具体依据/理由')
            if state=='NOT_APPLICABLE':
                if check['score'] is not None or check['criterion_id'] in {'Q05','Q07','Q14','Q15'}:
                    raise ValueError('不适用项不能计分，潜台词/立场/连续性/整体判断不得略过')
            elif check['score'] is None or not check['evidence_refs']:
                raise ValueError('评分须提供分数和可追溯证据引用')
        for ref in check['evidence_refs']:
            try:resolve_pointer(segment['director_plan'],ref)
            except (KeyError,IndexError,ValueError,TypeError) as error:
                raise ValueError(f'证据引用不存在：{ref}') from error
    if review['reviewer_kind']=='UNASSIGNED' and any(c['status']!='UNREVIEWED' for c in review['checks']):
        raise ValueError('已评审记录必须明确真实评审来源')
    if review['reviewer_kind']!='UNASSIGNED' and (not isinstance(review['reviewer'],str) or not review['reviewer'].strip()):
        raise ValueError('需要记录评审者')
    if review['verdict'] in {'ACCEPTABLE','EXCELLENT'}:
        if review['reviewer_kind']!='HUMAN' or any(c['status']=='UNREVIEWED' for c in review['checks']):
            raise ValueError('导演自审/合成测试/未完成评审不能冒充人工质量通过')
    if review['stage']!='DIRECTOR_PLAN':
        path=Path(review['artifact_path'] or '')
        if verify_artifact(review['stage'],str(path))!=review['artifact_sha256']:
            raise ValueError('评审画面已变化或不存在，不能复用旧评审')
    return review


class ReviewStore:
    def __init__(self,root):self.root=Path(root)
    def save(self,review,doc):
        validate_review(review,doc)
        path=self.root/(identifier(review['review_id'])+'.json')
        with locked(path):
            if path.exists():raise ValueError('已保存评测不可覆盖；请新建一条复评记录')
            atomic_write(path,review)
        return path
    def list_current(self,doc):
        valid=[]
        for path in sorted(self.root.glob('*.json')):
            review=json.loads(path.read_text(encoding='utf-8'))
            if review['project_id']!=doc['state']['project_id']:continue
            try:validate_review(review,doc)
            except ValueError:continue
            valid.append(review)
        return valid


def render_review(review):
    by_id={i['id']:i for i in rubric()['items']}
    lines=[f"# 导演质量评测表｜{review['case_id']} {review['segment_id']} v{review['plan_revision']}",f"\n阶段：{review['stage']}；评审来源：{review['reviewer_kind']}；结论：{review['verdict']}",'\n0–4 为本轮评测量尺，不是行业定论。N/A 不扣分，所有判断须有具体依据。','\n| 项目 | 检查问题 | 状态/分数 | 审阅依据 |','|---|---|---|---|']
    for check in review['checks']:
        item=by_id[check['criterion_id']]
        evidence=check['evidence'].replace('|','\\|').replace('\n','<br>') or '待人工审阅'
        lines.append(f"| {item['id']} {item['label']} | {item['question']} | {check['status']} / {check['score'] if check['score'] is not None else '—'} | {evidence} |")
    lines += ['\n不得按 POV、荷兰角或极端机位数量打分。未生成画面时，本表只能评书面导演方案。']
    return '\n'.join(lines)+'\n'
