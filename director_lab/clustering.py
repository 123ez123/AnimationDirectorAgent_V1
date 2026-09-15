"""稳定失败因果聚类；单例、单Judge或人工留出集不能触发通用规则。"""
from collections import defaultdict
from .common import ROOT,read,digest

def clusters(cases,config):
    tax=read(ROOT/'taxonomy.json');groups=defaultdict(list)
    for cid,c in cases.items():
        if c['case']['origin']=='HUMAN_GOLDEN':continue
        if c.get('status')!='COMPLETE':continue
        votes=defaultdict(dict)
        for judge,r in c['reviews'].items():
            for f in r['failures']:
                # 按类型+可核对的原因机制聚类，而不是按“总分低”乱加规则。
                if f['cause_code']!=tax[f['type']]['cause_code']:raise ValueError('失败因果类型不匹配')
                key=(f['type'],f['cause_code']);votes[key][judge]=f
        for key,support in votes.items():
            if len(support)>=config['patch']['judge_agreement_min']:
                groups[key].append({'case_id':cid,'category':c['case']['category'],'judges':sorted(support),'causes':[v['cause'] for v in support.values()],'modules':tax[key[0]]['modules']})
    result=[]
    for (kind,cause),items in groups.items():
        eligible=len(items)>=config['patch']['min_cases'] and len({x['category'] for x in items})>=config['patch']['min_categories']
        result.append({'cluster_id':'cluster_'+digest([kind,cause,sorted(x['case_id'] for x in items)])[:16],'type':kind,'cause_code':cause,'case_ids':sorted(x['case_id'] for x in items),'distinct_cases':len(items),'categories':sorted({x['category'] for x in items}),'support':items,'modules':tax[kind]['modules'],'eligible_for_rule':eligible})
    return sorted(result,key=lambda c:(-c['distinct_cases'],c['cluster_id']))

def engineer_packet(items,snapshot):
    chosen=[c for c in items if c['eligible_for_rule']]
    if not chosen:raise ValueError('没有满足跨例跨类别共同原因的聚类')
    modules=sorted({m for c in chosen for m in c['modules']})
    # Engineer得到聚合原因和相关现有文本，不得到原案例/导演答案/私有Judge初评。
    return {'clusters':[{'cluster_id':c['cluster_id'],'type':c['type'],'cause_code':c['cause_code'],'distinct_cases':c['distinct_cases'],'case_ids':c['case_ids'],'categories':c['categories'],'causes':sorted({cause for i in c['support'] for cause in i['causes']}),'modules':c['modules']} for c in chosen], 'related_modules':{m:{'text':(snapshot/m).read_text(),'sha256':digest((snapshot/m).read_bytes())} for m in modules}}
