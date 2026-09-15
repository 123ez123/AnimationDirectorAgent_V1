"""硬规则自动检查；导演质量用逐条有依据的审核，不伪装成审美自动评分。"""
import hashlib
import json
import re
from .resources import read_text
from .validators import validate_schema, validate_duration, validate_timeline, validate_continuity, validate_no_bgm, validate_music_directives


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()


def rules():
    return json.loads(read_text('config/qc_rules.json'))['rules']


def validate_plan(plan, segment, profile, registry, previous_end=None, spatial_truth=()):
    validate_schema('director_plan', plan)
    if plan['segment_id'] != segment['segment_id']:
        raise ValueError('导演方案段号与当前段不一致')
    if plan['dramatic_goal'] != segment['dramatic_goal'] or plan['emotion_curve'] != segment['emotion_curve']:
        raise ValueError('导演方案不能静默改变段落的戏剧目的或情绪曲线')
    duration = segment['estimated_duration_sec']
    validate_duration(duration, profile)
    validate_timeline(plan['shots'], duration)
    validate_no_bgm(plan['audio'])
    validate_music_directives(plan)
    validate_continuity(plan, duration, previous_end, spatial_truth)
    for change in plan['continuity']['entry_changes']:
        if change['script_excerpt'] not in segment['script_span']:
            raise ValueError('入口连续性重置必须引用当前段原始剧本中的场景或时间切换，不能用新写的理由代替剧本依据')
    if registry.pending(segment['required_assets']):
        raise ValueError('本段资产门未通过')
    characters = set(plan['continuity']['start']['characters']) | set(plan['continuity']['end']['characters'])
    if set(plan['performance']) != characters or set(plan['subtext']) != characters:
        raise ValueError('出镜角色必须全部有表演与潜台词，不能让倾听者待机')
    for dialogue in plan['audio']['dialogue']:
        if not any(dialogue.startswith(name + colon) for name in characters for colon in ('：', ':')):
            raise ValueError('对白必须明确标注本段角色名和台词')
    for performance in plan['performance'].values():
        if performance['goal'] == performance['subtext'] == '无':
            raise ValueError('角色目标与潜台词不能全部缺失')
    for shot in plan['shots']:
        if re.search(r'为了.*丰富|丰富镜头|随机|炫技', shot['motivation']):
            raise ValueError('镜头动机不能是随机添加技巧或为了丰富')


class QCEngine:
    def run(self, plan, segment, profile, registry, previous_end=None, spatial_truth=()):
        items = []
        try:
            validate_plan(plan, segment, profile, registry, previous_end, spatial_truth)
            items.append({'id': 'HARD', 'passed': True, 'evidence': 'Schema、资产、时长、时间轴、动机、连续性、声音硬校验通过'})
        except ValueError as error:
            items.append({'id': 'HARD', 'passed': False, 'evidence': str(error)})
        checks = plan.get('qc_review', {}).get('checks', {})
        required = {r['id'] for r in rules()}
        if set(checks) != required:
            items.append({'id': 'CHECKLIST', 'passed': False, 'evidence': f'必须逐项审核，缺少 {sorted(required - set(checks))}；多余 {sorted(set(checks) - required)}'})
        for rule in rules():
            check = checks.get(rule['id'], {})
            items.append({'id': rule['id'], 'passed': check.get('passed') is True and bool(str(check.get('evidence', '')).strip()), 'evidence': check.get('evidence', '缺少审核依据'), 'source': rule['source']})
        return {'passed': all(item['passed'] for item in items), 'plan_hash': fingerprint(plan), 'reviewer': plan.get('qc_review', {}).get('reviewer'), 'items': items}
