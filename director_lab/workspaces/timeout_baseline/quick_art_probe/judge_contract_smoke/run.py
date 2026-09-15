from pathlib import Path
import json
import time
from director_lab.common import ROOT, read, write
from director_lab.contracts import role_instruction, role_schema, validate_judgment
from director_lab.workflow import JUDGE_OUTPUT_CONTRACT, public_scorecard
from director_lab.executor import IsolatedExecutor

base=Path(__file__).resolve().parent
packet=read(base.parent/'evaluation'/'quick_dialogue_lamp'/'director_packets'/'quick_dialogue_lamp.json')
payload={
    'director_packet': packet,
    'scorecard': public_scorecard(),
    'failure_taxonomy': read(ROOT/'taxonomy.json'),
    'judge_output_contract': JUDGE_OUTPUT_CONTRACT,
    'task':'独立初评完整剧本与全部段；JSONPointer相对于director_packet根，初评不可协商。'
}
started=time.monotonic()
record={'purpose':'验证 Judge 输出引用合同；不构成艺术评分或完整案例结果','role':'performance_judge','started_at':time.time()}
try:
    actor=IsolatedExecutor(audit_dir=base/'calls')
    response=actor.call_stage('performance_judge',payload,role_instruction('performance_judge'),role_schema('performance_judge'),'PERFORMANCE_JUDGE',360)
    validate_judgment(response,packet)
    record.update(status='COMPLETE',duration_sec=time.monotonic()-started,response=response)
except Exception as error:
    record.update(status='ERROR',duration_sec=time.monotonic()-started,error_type=type(error).__name__,error=str(error))
write(base/'result.json',record)
print(json.dumps({k:v for k,v in record.items() if k!='response'},ensure_ascii=False))
