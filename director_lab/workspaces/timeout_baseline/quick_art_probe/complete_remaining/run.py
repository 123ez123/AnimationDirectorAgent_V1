from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import json
import time
from director_lab.common import ROOT, read, write, digest
from director_lab.executor import IsolatedExecutor
from director_lab.loop import DirectorLab
from director_lab.workflow import FrozenWorkflow

base=Path(__file__).resolve().parent
workspace=base.parent
inputs={c['case_id']:c for c in read(workspace/'inputs.json')['cases']}
case_ids=['quick_danger_crane','quick_quiet_cup']
actor=IsolatedExecutor(audit_dir=workspace/'calls')
# 使用原有快照和检查点；只继续尚未完成的阶段。
# 版本库位于 timeout_baseline；quick_art_probe 只保存本次探针的检查点和结果。
lab=DirectorLab(workspace.parent,executor=actor)
state=lab.versions.state()
execution=read(ROOT/'execution_config.json')

def run(case_id):
    folder=workspace/'evaluation'/case_id
    return FrozenWorkflow(lab.versions.snapshot(state['active']),folder,actor,lab.config,lab.identity,execution).run_case(inputs[case_id])

out={'purpose':'快速探针剩余两例，从已保存检查点恢复；不修改导演模块或评分标准','started_at':time.time(),'cases':{}}
with ThreadPoolExecutor(max_workers=2) as pool:
    futures={pool.submit(run,cid):cid for cid in case_ids}
    for future in as_completed(futures):
        cid=futures[future]
        try: out['cases'][cid]=future.result()
        except Exception as error: out['cases'][cid]={'case_id':cid,'status':'ERROR','outcome':'HARNESS_ERROR','error':str(error)}
        write(base/'result.json',out)
        print(json.dumps({'case_id':cid,'status':out['cases'][cid]['status'],'outcome':out['cases'][cid].get('outcome')},ensure_ascii=False),flush=True)
out['finished_at']=time.time();write(base/'result.json',out)
