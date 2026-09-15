"""已输出段的人工修订建独立复评项目；原版本保留，新版仍须重新确认。"""
from copy import deepcopy
from uuid import uuid4
from agent_core import DirectorRuntime,AssetRegistry,AssetStatus
from agent_core.qc import fingerprint
from .review import current
from .storage import atomic_write


def fork_revision(session,failure_id,source_doc,corrected_plan,actor,kind='HUMAN'):
    record=session.corpus.summary(failure_id);original=record['record'];segment=current(source_doc)
    if kind!=record['origin'] or not actor.strip():raise ValueError('复评必须保留反馈的真实来源')
    if source_doc['state']['project_id']!=original['project_id'] or segment['segment_id']!=original['segment_id']:
        raise ValueError('复评来源与失败案例不符')
    if record['record']['human_change'] is None:raise ValueError('须先记录具体人工修改')
    if corrected_plan['segment_id']!=original['segment_id'] or corrected_plan['qc_passed'] is not False:
        raise ValueError('复评方案须属于同一段，且重新等待 QC')
    # 只复评当前失败段；全剧本/全局理解仍保留为明确的原上下文，而非偷改原项目。
    project_id='revision_'+uuid4().hex[:20]
    runtime=DirectorRuntime.create(session.store,project_id,config=deepcopy(source_doc['config']))
    runtime.load_script(original['input_scene'])
    understanding=deepcopy(source_doc['understanding'])
    understanding['continuity_risks'].append('这是独立失败段复评；原全剧本上下文见 phase15_revision_of 记录，不能把结果视为原整集完成。')
    runtime.record_understanding(understanding)
    assets=AssetRegistry(segment['asset_snapshot']).assets
    declared=[]
    for asset in assets.values():
        clone=deepcopy(asset);clone.status=AssetStatus.OPTIONAL if asset.status==AssetStatus.OPTIONAL else AssetStatus.UNKNOWN
        clone.path_or_ref=None;clone.image_paths=[];clone.image_hashes={};clone.visual_review=None;clone.user_confirmed_missing=False
        declared.append(clone.to_dict())
    runtime.request_assets({'assets':declared})
    available=[]
    for asset in assets.values():
        if asset.status==AssetStatus.MODEL_GENERATED:
            actual=next((h['user_text'] for h in reversed(source_doc['history']) if h['action']=='confirm_missing' and h['asset_id']==asset.asset_id),None)
            if actual is None:raise ValueError('缺少原用户无资产决定，不能伪造复评资产确认')
            runtime.confirm_missing(asset.asset_id,actual,asset.generation_constraints)
        elif asset.status==AssetStatus.AVAILABLE:
            runtime.register_image(asset.asset_id,asset.image_paths);available.append(asset)
    runtime.close_asset_decision()
    for asset in available:
        review=deepcopy(asset.visual_review)
        copied=AssetRegistry(session.store.load(project_id)['assets']).assets[asset.asset_id]
        if sorted(asset.image_hashes.values())!=sorted(copied.image_hashes.values()):raise ValueError('复用视觉审阅须是逐字节相同图片')
        review['inspected_paths']=copied.image_paths
        runtime.review_image(asset.asset_id,review)
    if source_doc['spatial_truth']:runtime.set_spatial_truth(deepcopy(source_doc['spatial_truth']))
    runtime.finish_asset_review()
    mapping={k:deepcopy(segment[k]) for k in ['segment_id','estimated_duration_sec','dramatic_goal','emotion_curve','required_assets','complexity_notes']}
    mapping.update({'start_content':original['input_scene'],'end_content':original['input_scene']})
    runtime.map_segments([mapping]);pending=runtime.check_segment_assets()
    if pending:raise ValueError(f'复评仍有未决定资产：{pending}')
    provenance={'action':'phase15_revision_of','failure_id':failure_id,'original_project_id':original['project_id'],'original_segment_id':original['segment_id'],'original_plan_hash':original['original_plan_hash'],'original_full_script':original['full_script'],'origin':kind,'actor':actor,'no_approval_replayed':True,'asset_decisions_replayed_only':True}
    with session.store.transaction(project_id) as doc:doc['history'].append(provenance)
    plan=deepcopy(corrected_plan)
    # 切场入口已发生在父项目；复评子场景从既定入口开始，不再假装有未展示的前一段。
    plan['continuity']['entry_changes']=[]
    runtime.submit_plan(plan);qc=runtime.run_qc()
    link={'case_id':original['case_id'],'failure_id':failure_id,'project_id':project_id,'provenance':provenance,'qc_passed':qc['passed'],'approval_required':True}
    atomic_write(session.root/'revision_links'/(project_id+'.json'),link)
    if qc['passed']:session.corpus.attach_revision(failure_id,session.store.load(project_id),actor,kind)
    return link
