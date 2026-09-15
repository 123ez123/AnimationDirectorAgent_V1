"""可信调度器使用的冻结运行时进程；模型执行器不能读取这个工程目录。"""
import json
from pathlib import Path
import sys

# 每次从指定快照导入完整原运行时，候选仅改模块文本；不误用当前项目的agent_core。
snapshot=Path(sys.argv[1]).resolve();store_root=Path(sys.argv[2]).resolve()
sys.path.insert(0,str(snapshot))
from agent_core import DirectorRuntime,ProjectStore
from agent_core.project_store import validate_document
store=ProjectStore(store_root)
request=json.load(sys.stdin);action=request['action'];project=request['project_id']
if action=='create':
 r=DirectorRuntime.create(store,project,request['profile']);r.load_script(request['script'])
else:r=DirectorRuntime(store,project)
if action=='prepare':
 if store.load(project)['state']['state']=='DIRECTOR_UNDERSTANDING':r.record_understanding(request['understanding'])
 if store.load(project)['state']['state']=='REQUEST_PROJECT_ASSETS':r.request_assets(request['assets'])
 if store.load(project)['state']['state']=='PROJECT_ASSET_DECISION':
  for a in store.load(project)['assets']['assets']:
   if a['status'] in ('UNKNOWN','OPTIONAL'):r.confirm_missing(a['asset_id'],'让模型生成',[a['asset_id']+'：仅按本例原剧情身份/功能、当前方案位置尺度和商业动画风格生成；不伪造外部图片。'])
  r.close_asset_decision()
 if store.load(project)['state']['state']=='REVIEW_PROJECT_ASSETS':r.finish_asset_review()
elif action=='map':
 if store.load(project)['state']['state']=='SEGMENT_SCRIPT':r.map_segments(request['mapping'])
elif action=='check_assets':r.check_segment_assets()
elif action in ('plan','submit_plan'):
 doc=store.load(project);seg=doc['segments'][doc['state']['current_segment']-1]
 if seg['director_plan']!=request['plan'] or seg['qc_report'] is not None:r.submit_plan(request['plan'],revision_reason=request.get('reason'))
 if action=='plan':r.run_qc()
elif action=='qc':
 doc=store.load(project);seg=doc['segments'][doc['state']['current_segment']-1]
 if doc['state']['state']=='DIRECTOR_PLAN' and seg['director_plan'] and seg['qc_report'] is None:r.run_qc()
elif action=='advance':
 if request.get('workflow_mode')!='SYNTHETIC_BENCHMARK_ONLY':raise ValueError('禁止自动确认生产方案')
 # 每步原交易均已落盘。宿主中断后按真实状态继续，不能重复确认/生成。
 if store.load(project)['state']['state']=='WAIT_USER_APPROVAL':
  doc=store.load(project);seg=doc['segments'][doc['state']['current_segment']-1];r.approve('确认',seg['plan_revision'])
 if store.load(project)['state']['state']=='GENERATE_SEEDANCE_PROMPT':r.generate_prompt()
 if store.load(project)['state']['state']=='SEGMENT_COMPLETE':r.next_segment()
elif action not in ('create','doc'):raise ValueError('未知冻结运行时操作')
doc=store.load(project);validate_document(doc)
print(json.dumps({'doc':doc,'runtime_source':str(snapshot),'workflow_mode':'SYNTHETIC_BENCHMARK_ONLY'},ensure_ascii=False,allow_nan=False))
