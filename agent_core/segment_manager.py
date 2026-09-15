from copy import deepcopy
from .validators import validate_schema, validate_duration

MAP_FIELDS = {'segment_id', 'estimated_duration_sec', 'dramatic_goal', 'emotion_curve', 'start_content', 'end_content', 'required_assets', 'complexity_notes'}


def make_segments(mapping, profile, registry, script):
    if not isinstance(mapping, list) or not mapping:
        raise ValueError('段落地图不能为空')
    segments, ids, cursor = [], set(), 0
    for entry in mapping:
        if set(entry) != MAP_FIELDS:
            raise ValueError(f'段落地图字段必须为 {sorted(MAP_FIELDS)}，不接受未来段的详细方案')
        segment = {**deepcopy(entry), 'asset_gate_passed': False, 'director_plan_approved': False, 'seedance_prompt_generated': False, 'plan_revision': 0, 'script_span': entry.get('start_content', ''), 'asset_snapshot': None, 'director_plan': None, 'qc_report': None, 'approval': None, 'final_prompt': None, 'completed': False}
        validate_schema('segment_state', segment)
        validate_duration(segment['estimated_duration_sec'], profile)
        if segment['segment_id'] in ids:
            raise ValueError('段落 ID 重复')
        ids.add(segment['segment_id'])
        if len(set(segment['required_assets'])) != len(segment['required_assets']):
            raise ValueError('段落所需资产不能重复')
        for asset_id in segment['required_assets']:
            if asset_id not in registry.assets:
                raise ValueError(f'引用未登记资产：{asset_id}')
        if entry['start_content'] not in script or entry['end_content'] not in script:
            raise ValueError('段落起止内容必须来自原始剧本，不得凭空增加剧情')
        start = script.find(entry['start_content'], cursor)
        end_start = script.find(entry['end_content'], start)
        end = end_start + len(entry['end_content'])
        if start < cursor or script[cursor:start].strip() or end_start < start:
            raise ValueError('段落地图必须按原剧本顺序连续覆盖，不能漏掉、重叠或倒置剧情')
        segment['script_span'] = script[start:end]
        cursor = end
        segments.append(segment)
    if script[cursor:].strip():
        raise ValueError('段落地图没有覆盖完整剧本结尾')
    return segments
