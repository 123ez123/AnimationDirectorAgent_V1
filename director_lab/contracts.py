"""资料白名单与模型输出合同；不向任何角色提供其它角色的私有初评。"""
from copy import deepcopy
import re
from .common import ROOT,DIMENSIONS,JUDGES,read,validate,pointer,digest

SEMANTIC_HARD=('story_integrity','motivated_camera','no_technique_quotas')
FORBIDDEN_EVIDENCE=('qc_review','qc_report','qc_passed','director_reason','user_decisions')

def clean_packet(doc):
    # Judge看导演实际选择，删去作者自称通过、身份、版本与内部测试确认。
    segments=[]
    for s in doc['segments']:
        p=deepcopy(s['director_plan'])
        if p is None:raise ValueError('缺少段落方案，不允许部分片段冒充全例评分')
        for key in FORBIDDEN_EVIDENCE:p.pop(key,None)
        segments.append({'segment_id':s['segment_id'],'script_span':s['script_span'],'duration_sec':s['estimated_duration_sec'],'director_plan':p})
    return {'script':doc['script'],'segments':segments}

def validate_judgment(result,packet):
    validate('judgment',result)
    covered=set()
    for item in result['evidence']:
        covered.add(item['dimension'])
        for ref in item['refs']:
            if not re.match(r'^/segments/[0-9]+/director_plan/(performance|shots|timing|continuity|subtext)(/|$)',ref) or any(k in ref for k in FORBIDDEN_EVIDENCE):raise ValueError('评分必须引用实际导演方案，不能引用自审通过记录')
            pointer(packet,ref)
    if covered!=set(DIMENSIONS):raise ValueError('六维评分必须各有实际方案证据')
    hard_covered=set()
    for item in result['hard_evidence']:
        hard_covered.add(item['check'])
        has_plan=False
        for ref in item['refs']:
            is_plan=bool(re.match(r'^/segments/[0-9]+/director_plan/(performance|shots|timing|continuity|subtext)(/|$)',ref)) and not any(k in ref for k in FORBIDDEN_EVIDENCE)
            if not is_plan and not (item['check']=='story_integrity' and ref=='/script'):raise ValueError('硬规则必须引用实际方案内容，不能引用身份/时长元数据')
            has_plan=has_plan or is_plan;pointer(packet,ref)
        if not has_plan:raise ValueError('硬规则至少需要实际方案证据')
    if hard_covered!=set(SEMANTIC_HARD):raise ValueError('三项语义硬规则必须各有内容证据')
    taxonomy=read(ROOT/'taxonomy.json')
    for issue in result['failures']:
        expected=taxonomy[issue['type']]
        if issue['cause_code']!=expected['cause_code'] or not set(issue['modules'])<=set(expected['modules']):raise ValueError('失败因果与相关模块不匹配')
        for ref in issue['refs']:
            if not re.match(r'^/segments/[0-9]+/director_plan/(performance|shots|timing|continuity|subtext)(/|$)',ref) or any(k in ref for k in FORBIDDEN_EVIDENCE):raise ValueError('失败聚类必须有实际方案证据')
            pointer(packet,ref)
    if result['verdict']=='PASS' and any(v!='PASS' for v in result['hard_checks'].values()):raise ValueError('硬规则失败不能判PASS')
    return result

def role_instruction(role):return (ROOT/'roles'/(role+'.md')).read_text(encoding='utf-8')

def role_schema(role,stage=None):
    name='screenplay' if role=='test_screenwriter' else 'judgment' if role in JUDGES else 'patch' if role=='skill_engineer' else 'preparation' if stage=='prepare' else 'mapping' if stage=='map' else 'director_plan'
    if name=='director_plan':return read(ROOT.parent/'schemas/director_plan.schema.json')
    return read(ROOT/'schemas'/(name+'.schema.json'))

def judge_policy_hash():
    return digest({j:role_instruction(j) for j in JUDGES}|{'scorecard':read(ROOT/'scorecard.json'),'taxonomy':read(ROOT/'taxonomy.json'),'judgment_schema':read(ROOT/'schemas/judgment.schema.json')})

def verify_case_record(record):
    from .gates import case_metrics
    if record.get('status')!='COMPLETE':return
    if record['input_hash']!=digest(record['case']) or record['director_packet']['script']!=record['case']['script']:raise ValueError('案例输入指纹不匹配')
    if set(record['reviews'])!=set(JUDGES):raise ValueError('案例缺独立初评')
    for review in record['reviews'].values():validate_judgment(review,record['director_packet'])
    from .hard_rules import hard_evidence
    doc=record.get('runtime_document')
    if not doc or clean_packet(doc)!=record['director_packet']:raise ValueError('完整冻结运行时证据缺失或方案不一致')
    hard=hard_evidence(doc)
    if hard!=record['hard_report']:raise ValueError('硬规则摘要与完整运行时证据不一致')
    expected=case_metrics(record['reviews'],hard['passed'])
    if expected!=record['metrics']:raise ValueError('聚合分数与三份独立初评不一致')


def verify_batch_contract(records,policy_hash,executor_identity):
    # 轮级合同必须和每例一致，避免执行中换Judge后把旧分混入连续达标。
    for record in records.values():
        if record.get('status')=='COMPLETE' and (record['judge_policy_hash']!=policy_hash or record['executor_identity']!=executor_identity):raise ValueError('同批案例使用了不同Judge或执行器合同')
