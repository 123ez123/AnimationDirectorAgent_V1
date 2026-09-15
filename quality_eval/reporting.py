"""随时刷新真实案例台账；合成控制和真实评测成绩分开。"""
from agent_core.project_store import now
from .storage import atomic_write


def refresh(session):
    cases=[];approvals=0;human_reviews=0;videos=0
    for directory in sorted(session.cases_root.iterdir()):
        if not directory.is_dir() or not (session.root/'sessions'/(directory.name+'.json')).exists():continue
        ledger=session.ledger(directory.name)
        if ledger['run_origin']!='REAL_CANDIDATE':continue
        cases.append(ledger)
        doc=session.store.load('eval_'+directory.name)
        approvals+=sum(s['approval'] is not None for s in doc['segments'])
        human_reviews+=ledger['completed_current_human_review_count']
        videos+=ledger['real_video_evaluated']
    result={'snapshot_time':now(),'case_origin':'ORIGINAL_CANDIDATES','real_human_approvals':approvals,'completed_current_human_reviews':human_reviews,'cases_with_completed_current_video_review':videos,'cases':cases,'completed_case_count':sum(c['case_workflow_complete'] for c in cases),'traditional_animation_quality_claim':'UNPROVEN','note':'当前段评测计数不代表长文戏全部段落已评完，也不自动声明五类导演能力稳定。'}
    atomic_write(session.root/'real_case_ledger.json',result)
    return result
