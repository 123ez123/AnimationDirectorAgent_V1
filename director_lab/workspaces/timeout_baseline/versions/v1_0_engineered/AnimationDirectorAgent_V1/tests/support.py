"""仅用于回归测试的合成剧本与导演方案，不声称通过真实成片审核。"""
from copy import deepcopy
from agent_core import Asset, AssetRegistry, DirectorRuntime
from agent_core.qc import rules

SCRIPT = '小林在码头听见木箱后异响。小林看向木箱，眼睛先停住，头随后转动。小林后退一步，稳住重心。'


def understanding():
    return {'summary': '码头异响让小林从平静转为警惕。', 'story_goal_and_conflict': ['小林想确认声源，却不敢靠近。'], 'relationships_and_subtext': ['小林表面镇定，身体暴露戒备。'], 'emotion_curve': ['平静 → 注意 → 警惕'], 'beats': ['听见异响', '观察木箱', '后退稳住'], 'camera_opportunities': ['先留在小林反应上再发现声源'], 'continuity_risks': ['护栏、木箱位置及小林站位须连续']}


def manifest(optional=False):
    return {'assets': [Asset('hero', 'character').to_dict(), Asset('dock', 'scene').to_dict()] + ([Asset('decoration', 'prop', critical=False).to_dict()] if optional else [])}


def mapping(duration=12, count=1, optional=False):
    contents = ['小林在码头听见木箱后异响。', '小林后退一步，稳住重心。']
    return [{'segment_id': f'S{i:02}', 'estimated_duration_sec': duration, 'dramatic_goal': '从平静转为警惕' if i == 1 else '压住慌乱并稳住重心', 'emotion_curve': ['平静', '警惕'] if i == 1 else ['警惕', '镇定'], 'start_content': contents[min(i - 1, 1)], 'end_content': contents[-1] if i == count else '小林看向木箱，眼睛先停住，头随后转动。', 'required_assets': ['hero', 'dock'] + (['decoration'] if optional else []), 'complexity_notes': '一个反应 Beat；两镜；无复杂多人调度。'} for i in range(1, count + 1)]


def snapshot():
    return {'characters': {'小林': {'position': '码头左侧', 'costume': '黄色雨衣', 'gaze': '木箱方向'}}, 'scene': {'box': '右后方', 'rail': '背景水平延伸'}, 'props': {}, 'axis': '小林到木箱轴线，摄影机留在靠海一侧', 'lighting': '阴天柔光，从左上方照入'}


def plan(segment=None, start=None):
    segment = segment or mapping()[0]
    start = deepcopy(start or snapshot())
    duration = segment['estimated_duration_sec']
    shots = []
    for i, (a, b) in enumerate([(0, duration * .4), (duration * .4, duration)], 1):
        shots.append({'shot_id': f'C{i}', 'start_sec': a, 'end_sec': b, 'purpose': '先让观众察觉角色警惕，再发现信息', 'subjectivity': 'semi_subjective', 'emotional_alignment': '站在小林的戒备一边', 'viewer_experience': '先感受迟疑，后确认声源', 'framing': '近景' if i == 1 else '中景', 'camera': '肩侧平视' if i == 1 else '小林肩后半主观 OTS', 'composition': '小林位于左三分之一，右侧留负空间', 'movement': '安静停留' if i == 1 else '轻微随头转动后停住', 'foreground': '护栏轻微遮挡画面下缘', 'action': '眼睛先停住，头晚半拍转动；指尖抓住雨衣；身体稳住', 'cut_reason': '等眼神停住后再揭示木箱', 'motivation': '由小林不敢靠近的心理控制信息揭示速度'})
    return {'segment_id': segment['segment_id'], 'dramatic_goal': segment['dramatic_goal'], 'emotion_curve': segment['emotion_curve'], 'subtext': {'小林': '想靠近确认，却压住害怕。'}, 'performance': {'小林': {'goal': '确认声源', 'subtext': '嘴上不说害怕，手指抓紧衣角。', 'emotion_curve': segment['emotion_curve'], 'action_chain': '眼神预备 → hold 半拍 → 头转动 → 轻微 overshoot → 肩膀 settle', 'weight_and_body': '重心先僵住，再向脚跟压下；手指收紧后松一点', 'gaze_and_head': '眼睛先向木箱，头随后转；躯干保持迟疑', 'expression_change': '平静 → 眉尾抬起 → 眼神停住 → 嘴角僵住', 'silent_reaction': '持续听声，指尖抓衣角又松开，不等待台词才动', 'reaction_delay_sec': .4}}, 'shots': shots, 'continuity': {'start': start, 'end': deepcopy(start), 'changes': [], 'entry_changes': [], 'scene_lock': ['木箱保持右后方；护栏保持背景水平；摄影机不越轴。'], 'constraints': ['服装保持黄色雨衣；不得交换站位或新增人物。']}, 'timing': ['眼神 anticipation；头转前 hold 0.4 秒；转头 action 后轻微 overshoot；肩膀 settle；reaction 延后。'], 'audio': {'dialogue': [], 'ambience': ['海风'], 'sfx': ['木箱后轻响'], 'bgm': 'FORBIDDEN'}, 'director_reason': '根据剧本的戒备情绪和原项目的信息延迟揭示、人味及分层动作方法设计。', 'qc_passed': False, 'qc_review': {'reviewer': '合成测试审核记录', 'checks': {rule['id']: {'passed': True, 'evidence': f"对应 {rule['source']}：测试方案以分层动作、非说话时抓衣角、0.4 秒迟疑、40/60 时间比例、有限视角 OTS、连续快照及禁止音乐覆盖本项；这是测试数据。"} for rule in rules()}}, 'user_decisions': []}


def prepared(store, project_id='demo', profile=30, count=1, duration=12, optional=False):
    runtime = DirectorRuntime.create(store, project_id, profile)
    runtime.load_script(SCRIPT)
    runtime.record_understanding(understanding())
    runtime.request_assets(manifest(optional))
    runtime.confirm_missing('hero', '确认没有', ['小林：年轻人，黄色雨衣；码头左侧，正常人类尺度，保持商业动画夸张轮廓。'])
    runtime.confirm_missing('dock', '让模型生成', ['码头：护栏位于背景，木箱在右后；按人类尺度设计，保持既定商业动画风格。'])
    runtime.close_asset_decision()
    runtime.finish_asset_review()
    runtime.map_segments(mapping(duration, count, optional))
    runtime.check_segment_assets()
    return runtime
