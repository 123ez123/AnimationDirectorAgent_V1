from copy import deepcopy
import re
from .asset_registry import AssetRegistry, AssetStatus
from .qc import fingerprint
from .resources import read_text
from .state_machine import explicit_confirmation
from .validators import flatten, validate_schema, validate_no_bgm, validate_prompt_constraints, validate_duration, validate_timeline

MUSIC_BAN = '禁止 BGM；禁止配乐；禁止背景音乐；不要自动生成音乐。'
# 这是项目采用的提交安全预算，不是导演方案或 JSON 档案的上限。
# 平台或接入端若公布更小限制，应调整此值；保留余量可避免模板与标点挤占额度。
SEEDANCE_SUBMISSION_MAX_CHARS = 4200
LABELS = {'goal': '角色目标', 'subtext': '潜台词', 'emotion_curve': '情绪变化', 'action_chain': '动作链', 'weight_and_body': '重心与肢体', 'gaze_and_head': '眼神 / 头部', 'expression_change': '表情变化', 'silent_reaction': '非说话时 reaction', 'reaction_delay_sec': '反应延迟（秒）'}
SHOT_LABELS = {'purpose': '目的', 'subjectivity': '主观性', 'emotional_alignment': '摄影机情绪立场', 'viewer_experience': '观众体验', 'framing': '景别', 'camera': '机位 / 高度 / 角度', 'composition': '构图', 'movement': '运镜', 'foreground': '前景 / 遮挡', 'fov': '焦段 / FOV', 'action': '画面动作', 'cut_reason': '切换理由', 'motivation': '为什么这样拍'}
SUBJECTIVITY = {'objective': '客观', 'subjective': '主观', 'semi_subjective': '半主观'}


def bullets(values):
    return '\n'.join('- ' + str(v) for v in values) or '- 无。'


def display(value):
    return ' → '.join(value) if isinstance(value, list) else str(value)


def performance_sections(performances):
    return '\n\n'.join('### ' + name + '\n' + '\n'.join(f'- {LABELS[key]}：{display(value)}' for key, value in data.items()) for name, data in performances.items())


def shot_sections(shots):
    return '\n\n'.join(f"### 镜头 {i}｜{shot['start_sec']}–{shot['end_sec']} 秒\n" + '\n'.join(f'- {label}：{SUBJECTIVITY.get(shot[key], shot[key])}' for key, label in SHOT_LABELS.items() if key in shot) for i, shot in enumerate(shots, 1))


def compact_model_generated_names(items):
    """只在提交版标明生成范围；具体资产约束仍保存在已确认的 JSON 档案。"""
    names = [item.split('：', 1)[0].strip() for item in items if '：' in item]
    return '、'.join(names) or '无'


def submission_constraints(constraints):
    """移除已由时间轴表达的结束快照和重复音频禁令，避免挤占模型执行信息。"""
    result = []
    for constraint in constraints:
        if constraint == MUSIC_BAN or constraint.startswith('结束 '):
            continue
        if '声音仅限' in constraint or 'MODEL_GENERATED' in constraint:
            continue
        if constraint not in result:
            result.append(constraint)
    return bullets(result)


def template(relative, values):
    source = read_text(relative)
    needed = set(re.findall(r'\{\{(\w+)\}\}', source))
    if needed - set(values):
        raise ValueError(f'模板缺少数据：{needed - set(values)}')
    # 一次替换，避免用户文本中的花括号再被当作模板代码执行。
    return re.sub(r'\{\{(\w+)\}\}', lambda m: str(values[m.group(1)]), source)


def verified(segment):
    plan, report = segment['director_plan'], segment['qc_report']
    if not plan or not report or report['passed'] is not True or report['plan_hash'] != fingerprint(plan):
        raise ValueError('当前方案尚未通过 QC，不允许提交用户或生成 Prompt')
    return plan


def build_prompt(segment, registry, profile):
    plan = verified(segment)
    approval = segment['approval']
    if not approval or not explicit_confirmation(approval.get('user_text')) or not segment['director_plan_approved'] or approval['plan_hash'] != fingerprint(plan) or approval['plan_revision'] != segment['plan_revision']:
        raise ValueError('生成 Prompt 前必须有相同方案版本的用户明确确认')
    refs, generated = [], []
    if registry.pending(segment['required_assets']):
        raise ValueError('当前段资产尚未确认或尚未审阅')
    for asset_id in segment['required_assets']:
        asset = registry.assets[asset_id]
        if asset.status == AssetStatus.AVAILABLE:
            if not asset.visual_review:
                raise ValueError('图片必须实际审阅后才可引用')
            for path in asset.image_paths:
                refs.append(f'@{asset_id}：{path}；严格保持身份、空间和美术特征。')
        elif asset.status == AssetStatus.MODEL_GENERATED:
            if not asset.user_confirmed_missing:
                raise ValueError('只能生成用户明确确认不存在的资产')
            generated.append(f"{asset_id}：{'；'.join(asset.generation_constraints)}")
        # OPTIONAL / 非关键 UNKNOWN 装饰不会阻塞，也不冒充用户同意模型生成。
    snapshot = flatten(plan['continuity']['start'])
    prompt = {'segment_id': segment['segment_id'], 'duration_sec': segment['estimated_duration_sec'], 'one_line_goal': plan['dramatic_goal'], 'assets': refs, 'model_generated_items': generated, 'scene_lock': plan['continuity']['scene_lock'] + [f'初始 {key}：{value}' for key, value in snapshot.items()], 'performances': {name: {k: deepcopy(v) for k, v in data.items() if k not in ('goal', 'subtext')} for name, data in plan['performance'].items()}, 'shots': [{k: deepcopy(v) for k, v in shot.items() if k not in ('purpose', 'emotional_alignment', 'viewer_experience', 'cut_reason', 'motivation')} for shot in plan['shots']], 'timing': deepcopy(plan['timing']), 'audio': deepcopy(plan['audio']), 'constraints': deepcopy(plan['continuity']['constraints']) + [MUSIC_BAN]}
    # 将有计划的结束状态和变更编入连续性区，禁止下一段猜测空间变化。
    prompt['scene_lock'] += [f"段落入口切换 {change['path']}：{change['before']} → {change['after']}。" for change in plan['continuity']['entry_changes']]
    prompt['constraints'] += [f"{change['at_sec']} 秒，{change['path']}：{change['before']} → {change['after']}。" for change in plan['continuity']['changes']]
    prompt['constraints'] += [f'结束 {key}：{value}' for key, value in flatten(plan['continuity']['end']).items()]
    validate_schema('seedance_prompt', prompt)
    validate_duration(prompt['duration_sec'], profile)
    validate_timeline(prompt['shots'], prompt['duration_sec'])
    validate_no_bgm(prompt['audio'])
    validate_prompt_constraints(prompt['constraints'])
    return prompt


def render_prompt(prompt, profile, *, segment=None):
    if segment is None:
        raise ValueError('渲染最终 Prompt 必须携带已确认段记录，不能绕过运行时确认门')
    expected = build_prompt(segment, AssetRegistry(segment['asset_snapshot']), profile)
    if expected != prompt:
        raise ValueError('渲染内容与用户已确认方案不一致')
    validate_schema('seedance_prompt', prompt)
    validate_duration(prompt['duration_sec'], profile)
    validate_timeline(prompt['shots'], prompt['duration_sec'])
    validate_no_bgm(prompt['audio'])
    validate_prompt_constraints(prompt['constraints'])
    # 完整方案、结束快照和资产生成约束仍保存在 final_prompt JSON 与导演设计稿。
    # 此处只生成提交给视频模型的短版，不能反向影响确认门、QC 或下一段连续性。
    output = template('prompts/seedance_submission_template.md', {
        'segment_id': prompt['segment_id'],
        'duration_sec': prompt['duration_sec'],
        'one_line_goal': prompt['one_line_goal'],
        'asset_refs': bullets(prompt['assets']),
        'model_generated_names': compact_model_generated_names(prompt['model_generated_items']),
        'scene_and_blocking': bullets(prompt['scene_lock']),
        'performance_sections': performance_sections(prompt['performances']),
        'shot_sections': shot_sections(prompt['shots']),
        'timing_notes': bullets(prompt['timing']),
        **{key: '；'.join(prompt['audio'][key]) or '无。' for key in ('dialogue', 'ambience', 'sfx')},
        'continuity_constraints': submission_constraints(prompt['constraints']),
    })
    if 'BGM=FORBIDDEN' not in output:
        raise ValueError('缺少 BGM=FORBIDDEN，禁止输出')
    if len(output) > SEEDANCE_SUBMISSION_MAX_CHARS:
        raise ValueError(f'Seedance 提交版超过 {SEEDANCE_SUBMISSION_MAX_CHARS} 字符；请先精简当前段的重复描述')
    return output


def render_plan(segment, registry):
    plan = verified(segment)
    decisions = []
    for asset_id in segment['required_assets']:
        asset = registry.assets[asset_id]
        decisions.append(f"{asset_id}：{asset.status.value}；" + ('模型生成；' + '；'.join(asset.generation_constraints) if asset.status == AssetStatus.MODEL_GENERATED else '已有资产必须参考。' if asset.status == AssetStatus.AVAILABLE else '低优先级未确认项。'))
    continuity = [f'初始 {k}：{v}' for k, v in flatten(plan['continuity']['start']).items()] + [f'结束 {k}：{v}' for k, v in flatten(plan['continuity']['end']).items()] + plan['continuity']['scene_lock'] + plan['continuity']['constraints']
    continuity += [f"段落入口 {c['source']}：{c['path']} 从 {c['before']} 到 {c['after']}；剧本依据：{c['script_excerpt']}；{c['reason']}" for c in plan['continuity']['entry_changes']]
    continuity += [f"{c['at_sec']} 秒，{c['path']}：{c['before']} → {c['after']}；{c['reason']}" for c in plan['continuity']['changes']]
    return template('prompts/director_plan_template.md', {'segment_id': segment['segment_id'], 'plan_revision': segment['plan_revision'], 'duration_sec': segment['estimated_duration_sec'], 'dramatic_goal': plan['dramatic_goal'], 'emotion_curve': display(plan['emotion_curve']), 'subtext': bullets(f'{k}：{v}' for k, v in plan['subtext'].items()), 'performance_sections': performance_sections(plan['performance']), 'shot_sections': shot_sections(plan['shots']), 'timing': bullets(plan['timing']), 'continuity': bullets(continuity), **{key: '；'.join(plan['audio'][key]) or '无。' for key in ('dialogue', 'ambience', 'sfx')}, 'qc_summary': bullets(f"{item['id']}：通过；{item['evidence']}" for item in segment['qc_report']['items']), 'user_decisions': '；'.join(plan['user_decisions']) or '无。', 'asset_decisions': bullets(decisions), 'director_reason': plan['director_reason']})
