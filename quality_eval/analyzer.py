"""自动发现结构事实与疑似 AI 味，不将词语命中转换成导演质量评分。"""
import math
import re
from statistics import mean, pstdev
from agent_core import AssetRegistry
from agent_core.qc import QCEngine, fingerprint
from agent_core.validators import validate_schema


def analyze(doc):
    index = doc['state']['current_segment']
    if index is None:
        raise ValueError('尚未进入段落设计')
    segment = doc['segments'][index - 1]
    plan = segment['director_plan']
    if not plan:
        raise ValueError('尚无当前段导演方案')
    previous = doc['segments'][index - 2]['director_plan']['continuity']['end'] if index > 1 else None
    registry = AssetRegistry(segment['asset_snapshot'])
    qc = QCEngine().run(plan, segment, doc['state']['max_duration_sec'], registry, previous, doc['spatial_truth'])
    observations, risks = [], []
    def fact(criterion, description, refs):
        observations.append({'criterion_id':criterion,'fact':description,'refs':refs})
    def risk(criterion, description, refs):
        risks.append({'criterion_id':criterion,'warning':description,'refs':refs,'requires_human_judgment':True})
    actor_text = ' '.join(p['action_chain'] for p in plan['performance'].values()) + ' '.join(plan['timing'])
    phases = {phase: bool(re.search(pattern, actor_text, re.I)) for phase,pattern in [('anticipation','anticipation|预备'),('hold','hold|停顿|屏住|停住'),('action','action|爆发|动作'),('overshoot','overshoot|过冲|惯性'),('settle','settle|收势|稳住|恢复')]}
    fact('Q01', {'phase_words_found':phases,'interpretation':'仅是文字证据，不代表动画真实有这些阶段。'}, ['/performance','/timing'])
    speakers={line.split('：',1)[0].split(':',1)[0] for line in plan['audio']['dialogue']}
    delays=[]
    for name,perform in plan['performance'].items():
        fact('Q02', f"{name}表情原文：{perform['expression_change']}", [f'/performance/{name}/expression_change'])
        if perform['expression_change'].strip() in {'惊讶','生气','高兴','悲伤','恐惧','惊讶表情','生气表情'}:
            risk('Q02', f'{name}只写了情绪标签，需要审阅变化过程。',[f'/performance/{name}/expression_change'])
        if name not in speakers:
            fact('Q03', f"{name}本段无对白，仍有反应原文：{perform['silent_reaction']}",[f'/performance/{name}/silent_reaction'])
        delays.append(perform['reaction_delay_sec'])
        fact('Q05', f"{name}潜台词原文：{perform['subtext']}",[f'/performance/{name}/subtext'])
    fact('Q04', {'declared_reaction_delays_sec':delays,'interpretation':'这些值未必对应同一刺激；必须按剧情核实。'}, ['/performance'])
    if len(delays)>1 and len(set(delays))==1:
        risk('Q04','全部反应延迟相同：核实是否同一刺激下的同步反应，不能据此直接判错。',['/performance'])
    for shot in plan['shots']:
        fact('Q07',f"{shot['shot_id']}：{shot['emotional_alignment']}；{shot['viewer_experience']}",[f"/shots/{plan['shots'].index(shot)}/emotional_alignment"])
        if re.search(r'\bPOV\b|主角视角|角色视角',shot['camera'],re.I):
            fact('Q08',f"{shot['shot_id']} 声明 POV；仍须核实眼高、视线、可见信息和身体前景。",['/shots'])
        if re.search(r'Dutch|荷兰|极低|极高|极端|俯拍|仰拍',shot['camera'],re.I):
            fact('Q09',f"{shot['shot_id']} 非常规机位动机：{shot['motivation']}",['/shots'])
    durations=[s['end_sec']-s['start_sec'] for s in plan['shots']]
    cv=pstdev(durations)/mean(durations) if len(durations)>1 else None
    fact('Q13',{'shot_durations_sec':durations,'coefficient_of_variation':cv,'interpretation':'变异系数只是时长分布事实，不是导演评分。'},['/shots'])
    if len(durations)>=3 and cv is not None and cv<.03:
        risk('Q13','三个以上镜头时长接近完全平均，需要判断是否由情绪而非等分驱动。',['/shots'])
    consecutive=0
    for shot in plan['shots']:
        composition=re.sub(r'非居中|不居中|避免居中|非对称','',shot['composition'])
        ordinary='平视' in shot['camera'] and '居中' in composition and '中景' in shot['framing']
        consecutive=consecutive+1 if ordinary else 0
        if consecutive==3:
            risk('Q10','出现连续三镜平视、居中、中景；请核实是否成立，而非自动补特效机位。',['/shots'])
    fact('Q11','构图/前景原文需结合空间、关系和图像人工核实。',['/shots'])
    fact('Q12','停顿与留白只能核对书面 timing，尚无试演或画面。',['/timing'])
    fact('Q14','起止快照和文字状态变化由原核心 QC 检查；画面视线和轴线仍须人工审阅。',['/continuity'])
    return {'kind':'AUTOMATIC_DIAGNOSTICS','project_id':doc['state']['project_id'],'segment_id':segment['segment_id'],'plan_revision':segment['plan_revision'],'plan_hash':fingerprint(plan),'core_qc':qc,'approval_recorded':segment['approval'] is not None,'final_prompt_generated':segment['final_prompt'] is not None,'observations':observations,'risks':risks,'quality_score':None,'human_verdict':'UNREVIEWED','claim':'本报告不证明接近传统动画或已去 AI 味。'}
