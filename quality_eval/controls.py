"""故意制造的退化对照，用于校准评测；不进入真实 Failure Corpus，不输出最终 Prompt。"""
from copy import deepcopy


def ablate(doc,kind):
    altered=deepcopy(doc);index=altered['state']['current_segment']
    if index is None:raise ValueError('对照需基于已进入的当前段')
    segment=altered['segments'][index-1];plan=segment['director_plan']
    if not plan:raise ValueError('对照需有原候选方案')
    if kind=='synchronous_reaction':
        for data in plan['performance'].values():
            data['reaction_delay_sec']=0
            data['silent_reaction']='保持静止，等轮到自己说话再做一个手势。'
            data['action_chain']='每句台词开始时做一个完整手势，结束时回原位。'
    elif kind=='emotion_label':
        for data in plan['performance'].values():data['expression_change']='惊讶'
    elif kind=='average_safe_camera':
        if len(plan['shots'])<3:
            seed=deepcopy(plan['shots'][0]);duration=segment['estimated_duration_sec']
            plan['shots']=[{**deepcopy(seed),'shot_id':f'BAD{i+1}','start_sec':duration*i/3,'end_sec':duration*(i+1)/3} for i in range(3)]
        duration=segment['estimated_duration_sec'];size=len(plan['shots'])
        for i,shot in enumerate(plan['shots']):
            shot.update({'start_sec':duration*i/size,'end_sec':duration*(i+1)/size,'framing':'中景','camera':'平视固定机位','composition':'人物居中，对称正反打'})
        for change in plan['continuity']['changes']:
            change['shot_id']=next(s['shot_id'] for s in plan['shots'] if s['start_sec']<=change['at_sec']<=s['end_sec'])
    elif kind=='unmotivated_dutch':
        plan['shots'][0]['camera']='无缘由的 Dutch angle 20度'
        plan['shots'][0]['motivation']='为了丰富镜头'
    elif kind=='wrong_continuity':
        actor=next(iter(plan['continuity']['end']['characters']))
        plan['continuity']['end']['characters'][actor]['position']='突然交换到另一个角色右边'
    else:raise ValueError('未知退化对照')
    segment['approval']=None;segment['director_plan_approved']=False;segment['final_prompt']=None;segment['seedance_prompt_generated']=False;segment['completed']=False
    return {'origin':'SYNTHETIC_ABLATION','control_type':kind,'not_a_human_failure':True,'document':altered}
