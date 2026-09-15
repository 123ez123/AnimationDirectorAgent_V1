"""从完整冻结运行时文档重算硬证据，摘要passed永远不是独立放行依据。"""
import re
from agent_core.project_store import validate_document
from .common import digest

def hard_evidence(doc):
    errors=[]
    try:validate_document(doc)
    except Exception as error:errors.append('冻结文档校验失败：'+str(error))
    segments=doc.get('segments',[])
    if not segments or doc.get('state',{}).get('state')!='PROJECT_COMPLETE':errors.append('没有完整逐段执行')
    strip=lambda x:re.sub(r'\s','',x)
    if strip(''.join(s.get('script_span','') for s in segments))!=strip(doc.get('script','')):errors.append('段落没有覆盖完整原剧本')
    actions=[h.get('action') for h in doc.get('history',[])]
    required=['load_script','understanding','request_assets','close_asset_decision','finish_asset_review','map_segments']
    try:
        indices=[actions.index(a) for a in required]
        if indices!=sorted(indices):errors.append('理解、项目资产、拆段顺序不正确')
    except ValueError:errors.append('缺少正常工作流记录')
    for s in segments:
        if not s.get('asset_gate_passed') or not s.get('qc_report') or not s['qc_report']['passed']:errors.append(s.get('segment_id','?')+'资产或QC失败')
        if not s.get('approval') or not s.get('completed'):errors.append('隔离回归的段状态链不完整')
        p=s.get('director_plan');final=s.get('final_prompt')
        if not p or p.get('audio',{}).get('bgm')!='FORBIDDEN' or not final or final.get('audio',{}).get('bgm')!='FORBIDDEN':errors.append('BGM禁令缺失')
    assets=doc.get('assets',{}).get('assets',[])
    if not assets or any(a['status']!='MODEL_GENERATED' or not a['user_confirmed_missing'] for a in assets):errors.append('虚拟资产世界来源决定不完整')
    for a in assets:
        if len([h for h in doc['history'] if h.get('action')=='confirm_missing' and h.get('asset_id')==a['asset_id']])!=1:errors.append('资产重复确认或遗漏')
    if actions.count('approve')!=len(segments) or actions.count('generate_prompt')!=len(segments):errors.append('逐段隔离测试确认与结构化输出数量不一致')
    return {'passed':not errors,'errors':errors,'source':'完整冻结ProjectStore.validate_document + 原QC + 原状态链与剧本覆盖复核','segments_checked':len(segments),'runtime_document_sha256':digest(doc),'production_confirmation_used':False}
