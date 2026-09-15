from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from numbers import Real
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from .resources import ROOT


@lru_cache(maxsize=None)
def schema_validator(name):
    schemas = {p.name: json.loads(p.read_text(encoding='utf-8')) for p in (ROOT / 'schemas').glob('*.json')}
    registry = Registry().with_resources((key, Resource.from_contents(value)) for key, value in schemas.items())
    for schema in schemas.values():
        Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schemas[name + '.schema.json'], registry=registry)


def validate_schema(name, value):
    errors = sorted(schema_validator(name).iter_errors(value), key=lambda e: str(list(e.path)))
    if errors:
        error = errors[0]
        raise ValueError(f"{name} Schema 不通过，位置 {list(error.path)}：{error.message}")


def validate_no_bgm(audio):
    validate_schema_audio = schema_validator('seedance_prompt').schema['properties']['audio']
    errors = list(Draft202012Validator(validate_schema_audio).iter_errors(audio))
    if errors:
        raise ValueError('声音必须仅含 dialogue / ambience / sfx，且 BGM=FORBIDDEN')
    # 禁止标记与正向音乐要求同时出现。对白里人物谈论音乐不等于要求生成音乐。
    for channel in ('ambience', 'sfx'):
        for text in audio[channel]:
            if re.search(r'bgm|background\s+music|配乐|背景音乐|音乐|旋律|奏乐|伴奏|soundtrack|melody|score|orchestra', text, re.I):
                raise ValueError(f'{channel} 中含音乐要求：{text}')


def validate_prompt_constraints(constraints):
    text = ' '.join(constraints)
    if not re.search(r'(禁止|不得生成)\s*BGM', text, re.I) or '禁止配乐' not in text or '禁止背景音乐' not in text:
        raise ValueError('必须同时明确禁止 BGM、配乐、背景音乐')


def validate_duration(duration_sec, max_duration_sec):
    if isinstance(duration_sec, bool) or not isinstance(duration_sec, Real) or not math.isfinite(duration_sec):
        raise ValueError('时长必须是有限数值')
    if duration_sec <= 0 or duration_sec > max_duration_sec:
        raise ValueError(f'时长 {duration_sec} 不在 (0, {max_duration_sec}] 内')


def validate_timeline(shots, duration):
    cursor = 0
    ids = set()
    for shot in shots:
        if shot['shot_id'] in ids:
            raise ValueError('镜头 ID 重复')
        ids.add(shot['shot_id'])
        start, end = shot['start_sec'], shot['end_sec']
        validate_duration(end, duration)
        if isinstance(start, bool) or not math.isfinite(start) or abs(start - cursor) > 1e-6 or end <= start:
            raise ValueError('镜头时间轴必须从 0 开始连续覆盖，不能重叠、倒序或留空')
        cursor = end
    if abs(cursor - duration) > 1e-6:
        raise ValueError('镜头总时长必须等于段落时长')


def flatten(value, prefix=''):
    result = {}
    for key, child in value.items():
        if '.' in key:
            raise ValueError('连续性字段名不能包含点号')
        path = f'{prefix}.{key}' if prefix else key
        if isinstance(child, dict):
            result.update(flatten(child, path))
        else:
            result[path] = child
    return result


def validate_continuity(plan, duration, previous_end=None, spatial_truth=()):
    continuity = plan['continuity']
    start, end = flatten(continuity['start']), flatten(continuity['end'])
    if previous_end is None and continuity['entry_changes']:
        raise ValueError('第一段没有上一结束状态，不接受入口连续性重置')
    if previous_end is not None:
        prior = flatten(previous_end)
        for change in continuity['entry_changes']:
            if prior.get(change['path']) != change['before'] or change['before'] == change['after']:
                raise ValueError('段落入口变更起点不匹配')
            if change['after'] is None:
                prior.pop(change['path'], None)
            else:
                prior[change['path']] = change['after']
        if prior != start:
            raise ValueError('当前段初始状态必须接续上一已完成段，或由原剧本中的场景/时间切换明确说明；禁止继承错误站位')
    for lock in spatial_truth:
        if lock['segment_id'] is not None and lock['segment_id'] != plan['segment_id']:
            continue
        # Blocking 的初始站位是该时间点的真值；之后的合法走位由动作记录接续。
        # 固定背景结构则始终锁定，不能因追求镜头表现而重设计。
        if lock['scope'] == 'initial':
            applies = lock['segment_id'] is not None or previous_end is None
            violated = applies and start.get(lock['path']) != lock['value']
        else:
            violated = start.get(lock['path']) != lock['value'] or end.get(lock['path']) != lock['value']
        if violated:
            raise ValueError(f"导演方案覆盖了空间真值：{lock['path']}，来源 {lock['source']}")
    # 按镜头中的实际动作顺序回放变化，禁止凭一个结束快照让人物瞬移。
    actual = dict(start)
    cursor = -1
    shots = {s['shot_id']: s for s in plan['shots']}
    for change in continuity['changes']:
        time = change['at_sec']
        if not math.isfinite(time) or not 0 <= time <= duration or time < cursor:
            raise ValueError('连续性变更时间错误')
        shot = shots.get(change['shot_id'])
        if shot is None or not shot['start_sec'] <= time <= shot['end_sec']:
            raise ValueError('连续性变更必须落在指定镜头内')
        path = change['path']
        if actual.get(path) != change['before'] or change['before'] == change['after']:
            raise ValueError('连续性变更的起点不匹配或没有实际变化')
        if change['after'] is None:
            actual.pop(path, None)
        else:
            actual[path] = change['after']
        cursor = time
    if actual != end:
        raise ValueError('结束快照包含未在动作中说明的站位、服装、道具或空间变化')


def validate_music_directives(value, key=''):
    """禁止在动作、约束等区域藏正向音乐指令；对白中讨论音乐仍允许。"""
    if key in {'dialogue', 'qc_review', 'director_reason'}:
        return
    if isinstance(value, dict):
        for child_key, child in value.items():
            validate_music_directives(child, child_key)
    elif isinstance(value, list):
        for child in value:
            validate_music_directives(child, key)
    elif isinstance(value, str):
        text = re.sub(r'(禁止|不得|不要|不允许|禁用)[^。；;\n]{0,10}?(BGM|音乐|配乐|music)', '', value, flags=re.I)
        if re.search(r'(播放|加入|添加|生成|响起|伴随|配上|启用|play|add|generate|include).{0,12}(音乐|配乐|BGM|music|soundtrack)|(?:音乐|配乐|BGM).{0,6}(响起|播放)', text, re.I):
            raise ValueError('方案含正向音乐要求，与禁止 BGM 规则冲突')
