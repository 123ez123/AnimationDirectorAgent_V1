"""评分与发布门禁：缺评/漏例不会成为通过；模型同意不替代人的确认。"""
from statistics import mean
from .common import DIMENSIONS,JUDGES
from .contracts import SEMANTIC_HARD

def case_metrics(reviews,hard_passed):
    if set(reviews)!=set(JUDGES):raise ValueError('必须有三个独立Judge完整初评')
    dims={d:mean(reviews[j]['scores'][d] for j in JUDGES) for d in DIMENSIONS}
    judge_totals={j:mean(reviews[j]['scores'].values()) for j in JUDGES}
    return {'dimensions':dims,'total':mean(dims.values()),'judge_totals':judge_totals,'judge_pass_count':sum(r['verdict']=='PASS' for r in reviews.values()),'ai_smell':max(r['ai_smell'] for r in reviews.values()),'hard_passed':hard_passed is True and all(r['hard_checks'][h]=='PASS' for r in reviews.values() for h in SEMANTIC_HARD)}

def release_gate(cases,expected_ids,config):
    t=config['release']; reasons=[]
    if not cases or set(cases)!=set(expected_ids):return {'passed':False,'reasons':['测试集为空、漏例或额外例；不能用部分结果发布'],'metrics':None}
    if any(c.get('status')!='COMPLETE' or c.get('metrics') is None for c in cases.values()):return {'passed':False,'reasons':['存在调用错误/未完成案例，没有真实完整评分'],'metrics':None}
    ms=[c['metrics'] for c in cases.values()]
    metrics={'overall':mean(m['total'] for m in ms),'dimensions':{d:mean(m['dimensions'][d] for m in ms) for d in DIMENSIONS},'ai_smell_mean':mean(m['ai_smell'] for m in ms),'case_count':len(ms),'hard_pass_rate':mean(bool(m['hard_passed']) for m in ms)}
    if metrics['overall']<t['overall_min']:reasons.append('综合平均不足')
    for dim,key in [('performance','performance_min'),('cinematography','cinematography_min'),('human_feel','human_feel_min')]:
        if metrics['dimensions'][dim]<t[key]:reasons.append(dim+'维度不足')
    if metrics['ai_smell_mean']>t['ai_smell_mean_max']:reasons.append('AI Smell全集平均过高')
    for cid,c in cases.items():
        m=c['metrics']
        if m['total']<t['case_min']:reasons.append(cid+'单例总分不足')
        if m['judge_pass_count']<t['judge_pass_min']:reasons.append(cid+'少于2/3Judge PASS')
        if m['ai_smell']>=t['ai_smell_case_exclusive_max']:reasons.append(cid+'存在明显AI Smell')
        if not m['hard_passed']:reasons.append(cid+'硬规则未100%通过')
    return {'passed':not reasons,'reasons':reasons,'metrics':metrics}

def regression_gate(parent,candidate,expected_ids,config,failed_ids):
    # 比较同输入同评分合同的完整证据；明显回退不能靠新例平均分冲淡。
    reasons=[];t=config['regression']
    if set(parent)!=set(expected_ids) or set(candidate)!=set(expected_ids):return {'passed':False,'reasons':['回归集覆盖不完整']}
    if not failed_ids or not set(failed_ids)<=set(expected_ids):return {'passed':False,'reasons':['失败重跑清单缺失或不在本轮全量回归输入中']}
    for cid in expected_ids:
        a=parent[cid];b=candidate[cid]
        if a.get('status')!='COMPLETE' or b.get('status')!='COMPLETE':reasons.append(cid+'缺完整评审');continue
        if a['input_hash']!=b['input_hash'] or a['judge_policy_hash']!=b['judge_policy_hash'] or a['executor_identity']!=b['executor_identity']:reasons.append(cid+'输入、Judge或模型配置不一致');continue
        x,y=a['metrics'],b['metrics']
        if not y['hard_passed']:reasons.append(cid+'候选硬规则失败')
        if x['judge_pass_count']>=2 and y['judge_pass_count']<2:reasons.append(cid+'原通过案例转为Judge失败')
        if x['total']-y['total']>t['case_drop_max']+1e-9:reasons.append(cid+'单例明显回退')
        for d in DIMENSIONS:
            if x['dimensions'][d]-y['dimensions'][d]>t['dimension_drop_max']+1e-9:reasons.append(cid+' '+d+'回退')
        if y['ai_smell']-x['ai_smell']>t['ai_smell_increase_max']:reasons.append(cid+' AI Smell加重')
    if reasons:return {'passed':False,'reasons':reasons}
    gain=mean(candidate[i]['metrics']['total']-parent[i]['metrics']['total'] for i in expected_ids)
    failed_gain=mean(candidate[i]['metrics']['total']-parent[i]['metrics']['total'] for i in failed_ids)
    if gain+1e-9<t['overall_gain_min']:reasons.append('整体提升不足，不能为单例扩规则')
    if failed_gain+1e-9<t['failed_cases_gain_min']:reasons.append('共同失败原因未获得足够改善')
    return {'passed':not reasons,'reasons':reasons,'overall_gain':gain,'failed_cases_gain':failed_gain}
