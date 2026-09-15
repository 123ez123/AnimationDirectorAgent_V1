from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import json
import time
from director_lab.common import ROOT, JUDGES, read, write
from director_lab.contracts import role_instruction, role_schema, validate_judgment
from director_lab.executor import IsolatedExecutor, OutputSchemaError
from director_lab.workflow import JUDGE_OUTPUT_CONTRACT, JUDGE_STAGE, public_scorecard, error_kind
from director_lab.hard_rules import hard_evidence
from director_lab.gates import case_metrics

base=Path(__file__).resolve().parent
source=base.parent/'evaluation'
case_ids=['quick_dialogue_lamp','quick_comedy_jar','quick_emotion_ticket']
actor=IsolatedExecutor(audit_dir=base/'calls')

def assess(case_id, role, packet):
    payload={
        'director_packet':packet, 'scorecard':public_scorecard(),
        'failure_taxonomy':read(ROOT/'taxonomy.json'),
        'judge_output_contract':JUDGE_OUTPUT_CONTRACT,
        'task':'独立初评完整剧本与全部段；JSONPointer相对于director_packet根，初评不可协商。'
    }
    started=time.monotonic(); errors=[]
    for attempt in range(1,4):
        try:
            response=actor.call_stage(role,payload,role_instruction(role),role_schema(role),JUDGE_STAGE[role],360)
            return {'status':'COMPLETE','attempts':attempt,'duration_sec':time.monotonic()-started,'review':validate_judgment(response,packet)}
        except Exception as error:
            # 业务 JSON 校验失败属于 MODEL_ERROR，永远不写成艺术分数。
            kind='MODEL_ERROR' if isinstance(error,(ValueError,OutputSchemaError)) else error_kind(error)
            errors.append({'attempt':attempt,'kind':kind,'error':str(error)})
            if kind not in ('MODEL_ERROR','INFRA_TIMEOUT') or attempt==3:
                return {'status':'ERROR','attempts':attempt,'duration_sec':time.monotonic()-started,'error_kind':kind,'errors':errors}

def evaluate(case_id):
    started=time.monotonic(); packet=read(source/case_id/'director_packets'/(case_id+'.json'))
    results={}
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures={pool.submit(assess,case_id,role,packet):role for role in JUDGES}
        for future in as_completed(futures):
            role=futures[future]; results[role]=future.result()
    reviews={role:item['review'] for role,item in results.items() if item['status']=='COMPLETE'}
    if set(reviews)!=set(JUDGES):
        return {'case_id':case_id,'status':'INFRA_FAIL','outcome':next(item['error_kind'] for item in results.values() if item['status']!='COMPLETE'),'reviews':reviews,'judge_runs':results,'duration_sec':time.monotonic()-started}
    doc=read(source/case_id/'runtime'/('lab_'+case_id+'.json'))
    hard=hard_evidence(doc)
    return {'case_id':case_id,'status':'COMPLETE','reviews':reviews,'judge_runs':results,'hard_report':hard,'metrics':case_metrics(reviews,hard['passed']),'duration_sec':time.monotonic()-started}

out={'purpose':'复用已完成导演方案的独立 Judge 重评；不重新生成剧本、拆段或导演方案','started_at':time.time(),'cases':{}}
for cid in case_ids:
    out['cases'][cid]=evaluate(cid)
    write(base/'result.json',out)
    print(json.dumps({'case_id':cid,'status':out['cases'][cid]['status'],'duration_sec':out['cases'][cid]['duration_sec']},ensure_ascii=False),flush=True)
out['finished_at']=time.time();write(base/'result.json',out)
