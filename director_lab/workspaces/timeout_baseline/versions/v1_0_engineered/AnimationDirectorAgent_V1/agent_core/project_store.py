from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
from .asset_registry import AssetRegistry, inspect_image
from PIL import Image
from .qc import fingerprint, validate_plan, QCEngine
from .state_machine import State, explicit_confirmation
from .validators import validate_schema, validate_duration


def now():
    return datetime.now(timezone.utc).isoformat()


def validate_document(doc):
    validate_schema('project_document', doc)
    state = doc['state']
    profile = state['max_duration_sec']
    if doc['config']['max_duration_sec'] != profile:
        raise ValueError('配置时长与项目状态不一致')
    validate_config(doc['config'])
    registry = AssetRegistry(doc['assets'])
    segments = doc['segments']
    ids = [s['segment_id'] for s in segments]
    if len(ids) != len(set(ids)):
        raise ValueError('段落 ID 重复')
    index = state['current_segment']
    if index is not None and not 1 <= index <= len(segments):
        raise ValueError('当前段索引越界')
    if segments and index is None:
        raise ValueError('有段落时必须有当前段索引')
    approved = []
    prior_end = None
    for i, segment in enumerate(segments, 1):
        validate_duration(segment['estimated_duration_sec'], profile)
        if index is not None and i > index and (segment['director_plan'] is not None or segment['completed'] or segment['approval']):
            raise ValueError('禁止提前设计或确认未来段')
        if i < (index or 1) and not segment['completed']:
            raise ValueError('上一段未完成，不能进入下一段')
        segment_registry = AssetRegistry(segment['asset_snapshot']) if segment['asset_snapshot'] is not None else registry
        if segment['asset_gate_passed'] and segment['asset_snapshot'] is None:
            raise ValueError('资产检查缺少本段资产快照')
        if segment['asset_snapshot'] is not None and set(segment_registry.assets) != set(segment['required_assets']):
            raise ValueError('本段资产快照与所需清单不一致')
        if not segment['completed'] and segment['asset_snapshot'] is not None:
            for asset_id, asset in segment_registry.assets.items():
                if asset.to_dict() != registry.assets[asset_id].to_dict():
                    raise ValueError('当前段资产在检查后发生变化，必须重新检查')
        if segment['director_plan']:
            validate_plan(segment['director_plan'], segment, profile, segment_registry, prior_end, doc['spatial_truth'])
        report, plan = segment['qc_report'], segment['director_plan']
        if plan and plan['qc_passed'] != bool(report and report['passed']):
            raise ValueError('QC 布尔值不能代替引擎记录')
        if report:
            if plan is None or report['plan_hash'] != fingerprint(plan):
                raise ValueError('QC 记录与导演方案版本不一致')
            expected = QCEngine().run(plan, segment, profile, segment_registry, prior_end, doc['spatial_truth'])
            if report != expected:
                raise ValueError('QC 记录不符合当前方案审核结果')
        if segment['approval']:
            approval = segment['approval']
            if not report or not report['passed'] or approval.get('plan_hash') != fingerprint(plan) or approval.get('plan_revision') != segment['plan_revision'] or not explicit_confirmation(approval.get('user_text')):
                raise ValueError('确认记录无效、过期或没有通过 QC')
            approved.append(i)
        if segment['director_plan_approved'] != bool(segment['approval']):
            raise ValueError('确认状态与确认记录不一致')
        if segment['seedance_prompt_generated'] != bool(segment['final_prompt']):
            raise ValueError('Prompt 状态与内容不一致')
        if segment['final_prompt']:
            if not segment['approval']:
                raise ValueError('没有用户确认，不能保存最终 Prompt')
            from .renderers import build_prompt
            if segment['final_prompt'] != build_prompt(segment, segment_registry, profile):
                raise ValueError('最终 Prompt 与已确认方案不一致')
        if segment['completed']:
            if not segment['final_prompt']:
                raise ValueError('没有最终 Prompt 不能完成当前段')
            prior_end = segment['director_plan']['continuity']['end']
    if approved != state['approved_segments']:
        raise ValueError('项目已确认列表与各段确认记录不一致')
    current = segments[index - 1] if index else None
    phase = State(state['state'])
    if phase != State.READ_SCRIPT and not doc['script'].strip():
        raise ValueError('当前状态缺少完整剧本')
    if phase not in {State.READ_SCRIPT, State.DIRECTOR_UNDERSTANDING} and doc['understanding'] is None:
        raise ValueError('当前状态缺少导演理解')
    if phase in {State.READ_SCRIPT, State.DIRECTOR_UNDERSTANDING, State.REQUEST_PROJECT_ASSETS, State.PROJECT_ASSET_DECISION, State.REVIEW_PROJECT_ASSETS, State.SEGMENT_SCRIPT} and segments:
        raise ValueError('项目资产与拆段前状态不得包含已执行段落')
    segment_phases = {State.CHECK_SEGMENT_ASSETS, State.DIRECTOR_PLAN, State.HUMAN_FEEL_QC, State.WAIT_USER_APPROVAL, State.GENERATE_SEEDANCE_PROMPT, State.SEGMENT_COMPLETE, State.NEXT_SEGMENT, State.PROJECT_COMPLETE}
    if phase in segment_phases and not current:
        raise ValueError('段落状态缺少当前段')
    if phase in {State.DIRECTOR_PLAN, State.HUMAN_FEEL_QC, State.WAIT_USER_APPROVAL, State.GENERATE_SEEDANCE_PROMPT} and not current['asset_gate_passed']:
        raise ValueError('进入导演流程前必须检查当前段资产')
    if phase in {State.WAIT_USER_APPROVAL, State.GENERATE_SEEDANCE_PROMPT} and (not current['qc_report'] or not current['qc_report']['passed']):
        raise ValueError('等待确认或生成 Prompt 时必须有通过的 QC')
    if phase == State.GENERATE_SEEDANCE_PROMPT and not current['approval']:
        raise ValueError('生成状态缺少明确用户确认')
    if phase in {State.SEGMENT_COMPLETE, State.NEXT_SEGMENT, State.PROJECT_COMPLETE} and not current['completed']:
        raise ValueError('完成状态缺少已完成 Prompt')
    if phase == State.PROJECT_COMPLETE and not all(s['completed'] for s in segments):
        raise ValueError('尚有未完成段落')


def validate_config(config):
    from .resources import read_text
    defaults = json.loads(read_text('config/defaults.json'))
    if set(config) != set(defaults):
        raise ValueError('配置字段不匹配')
    for key, value in defaults.items():
        if isinstance(value, bool) and config[key] is not True:
            raise ValueError(f'导演硬规则不能通过配置关闭：{key}')
        if key not in {'max_duration_sec', 'supported_duration_profiles_sec'} and config[key] != value:
            raise ValueError(f'本阶段只开放时长配置，不改导演方法：{key}')
    profiles = config['supported_duration_profiles_sec']
    if not isinstance(profiles, list) or not profiles or any(type(p) is not int or p <= 0 for p in profiles) or config['max_duration_sec'] not in profiles:
        raise ValueError('时长配置须是正整数 profile，且包含当前上限')


class ProjectStore:
    """单项目事务锁 + 原子替换；失败不保存，多个 CLI 不会互相覆盖。"""
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, project_id):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', project_id):
            raise ValueError('项目 ID 仅支持英文字母、数字、下划线、短横线，最多 80 字符')
        return self.root / (project_id + '.json')

    def load(self, project_id):
        doc = json.loads(self._path(project_id).read_text(encoding='utf-8'), parse_constant=lambda s: (_ for _ in ()).throw(ValueError(f'非法 JSON 数字：{s}')))
        if doc['state']['project_id'] != project_id:
            raise ValueError('文件与项目 ID 不匹配')
        validate_document(doc)
        return deepcopy(doc)

    def _write(self, path, doc):
        validate_document(doc)
        temp = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=self.root, prefix='.' + path.stem, suffix='.tmp', delete=False) as file:
                temp = Path(file.name)
                json.dump(doc, file, ensure_ascii=False, indent=2, allow_nan=False)
                file.write('\n')
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp, path)
            directory = os.open(self.root, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if temp and temp.exists():
                temp.unlink()

    def import_images(self, project_id, paths):
        self._path(project_id)
        directory = self.root / '_images' / project_id
        directory.mkdir(parents=True, exist_ok=True)
        copied = []
        for source in paths:
            digest = inspect_image(source)
            with Image.open(source) as image:
                suffix = {'PNG': '.png', 'JPEG': '.jpg', 'GIF': '.gif', 'WEBP': '.webp'}[image.format]
            destination = directory / (digest + suffix)
            if destination.exists():
                if inspect_image(str(destination)) != digest:
                    raise ValueError('项目图片副本已损坏，不能继续沿用旧审阅')
            else:
                temporary = None
                try:
                    with tempfile.NamedTemporaryFile('wb', dir=directory, delete=False) as file:
                        temporary = Path(file.name)
                        file.write(Path(source).read_bytes())
                        file.flush()
                        os.fsync(file.fileno())
                    if inspect_image(str(temporary)) != digest:
                        raise ValueError('导入期间源图片发生变化，请重新导入')
                    os.replace(temporary, destination)
                finally:
                    if temporary and temporary.exists():
                        temporary.unlink()
            if str(destination) not in copied:
                copied.append(str(destination))
        return copied

    def create(self, doc):
        path = self._path(doc['state']['project_id'])
        with self._lock(path):
            if path.exists():
                raise ValueError('项目已存在，不能覆盖')
            self._write(path, doc)

    @contextmanager
    def _lock(self, path):
        with path.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    @contextmanager
    def transaction(self, project_id):
        path = self._path(project_id)
        with self._lock(path):
            doc = self.load(project_id)
            revision = doc['revision']
            yield doc
            doc['revision'] = revision + 1
            self._write(path, doc)
