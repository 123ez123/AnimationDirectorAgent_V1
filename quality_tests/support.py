from quality_eval.session import EvaluationSession
from quality_eval.review import make_review


def staged(root,case_id='comedy'):
    session=EvaluationSession(root)
    session.prepare(case_id,origin='SYNTHETIC_TEST')
    assets=[a['asset_id'] for a in session.store.load('eval_'+case_id)['assets']['assets']]
    session.decide_missing(case_id,assets,'确认没有','临时测试的合成资产输入',origin='SYNTHETIC_TEST')
    if session.after_asset_decisions(case_id):raise AssertionError('合成决定后资产门不应阻塞')
    report=session.stage_first_plan(case_id)
    if not report['passed']:raise AssertionError(report)
    return session


def filled_review(doc,case_id='comedy',kind='HUMAN'):
    review=make_review(doc,case_id)
    review['reviewer']='临时测试审核者，不是真实专家'
    review['reviewer_kind']=kind
    review['verdict']='ACCEPTABLE' if kind=='HUMAN' else 'PENDING'
    for c in review['checks']:
        c.update({'status':'SCORED','score':3,'evidence':'合成测试：检查当前方案对应字段，测试保存和引用机制，不作为实际质量证据。','evidence_refs':['/shots/0/motivation']})
    return review
