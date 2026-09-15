from __future__ import annotations

from copy import deepcopy
import json
from .asset_registry import Asset, AssetRegistry, AssetStatus
from .project_store import now, validate_config
from .qc import QCEngine, fingerprint, validate_plan
from .renderers import build_prompt, render_plan, render_prompt
from .resources import read_text
from .segment_manager import make_segments
from .state_machine import ProjectState, State
from .validators import validate_schema, flatten

ACTIONS = {
    'READ_SCRIPT': '导入完整剧本', 'DIRECTOR_UNDERSTANDING': '提交导演理解', 'REQUEST_PROJECT_ASSETS': '列出项目资产', 'PROJECT_ASSET_DECISION': '登记已有资产或明确确认没有，然后关闭项目资产决策', 'REVIEW_PROJECT_ASSETS': '实际看图并登记审阅结果，然后完成项目资产审阅', 'SEGMENT_SCRIPT': '提交 Beat 段落地图', 'CHECK_SEGMENT_ASSETS': '检查当前段资产', 'DIRECTOR_PLAN': '提交或修改当前段导演方案，然后运行 QC', 'HUMAN_FEEL_QC': '运行当前方案 QC', 'WAIT_USER_APPROVAL': '阅读导演方案并明确确认，或提出修改', 'GENERATE_SEEDANCE_PROMPT': '生成当前已确认段的 Seedance Prompt', 'SEGMENT_COMPLETE': '进入下一段', 'PROJECT_COMPLETE': '项目完成', 'NEXT_SEGMENT': '检查下一段资产'}


class DirectorRuntime:
    def __init__(self, store, project_id):
        self.store, self.project_id = store, project_id

    @classmethod
    def create(cls, store, project_id, profile=None, config=None):
        config = deepcopy(config) if config is not None else json.loads(read_text('config/defaults.json'))
        if profile is not None:
            config['max_duration_sec'] = profile
        validate_config(config)
        state = ProjectState(project_id, max_duration_sec=config['max_duration_sec'])
        store.create({'format_version': 1, 'revision': 0, 'state': state.to_dict(), 'script': '', 'understanding': None, 'config': config, 'assets': {'assets': []}, 'segments': [], 'history': [{'at': now(), 'action': 'create', 'profile': state.max_duration_sec}], 'spatial_truth': []})
        return cls(store, project_id)

    def _require(self, doc, *states):
        if State(doc['state']['state']) not in states:
            raise ValueError(f"当前状态 {doc['state']['state']} 不允许此操作")

    def _move(self, doc, next_state, evidence=None):
        state = ProjectState(**doc['state'])
        state.transition(next_state, evidence=evidence)
        doc['state'] = state.to_dict()

    def _history(self, doc, action, **detail):
        doc['history'].append({'at': now(), 'action': action, 'segment': doc['state']['current_segment'], **deepcopy(detail)})

    def _current(self, doc):
        index = doc['state']['current_segment']
        if index is None:
            raise ValueError('尚未选择当前段')
        return doc['segments'][index - 1]

    def _previous(self, doc):
        index = doc['state']['current_segment']
        return deepcopy(doc['segments'][index - 2]['director_plan']['continuity']['end']) if index and index > 1 else None

    def load_script(self, text):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.READ_SCRIPT)
            if not isinstance(text, str) or not text.strip():
                raise ValueError('完整剧本不能为空')
            doc['script'] = text
            self._move(doc, State.DIRECTOR_UNDERSTANDING)
            self._history(doc, 'load_script')

    def record_understanding(self, understanding):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.DIRECTOR_UNDERSTANDING)
            validate_schema('understanding', understanding)
            doc['understanding'] = deepcopy(understanding)
            self._move(doc, State.REQUEST_PROJECT_ASSETS)
            self._history(doc, 'understanding')

    def request_assets(self, manifest):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.REQUEST_PROJECT_ASSETS)
            registry = AssetRegistry(manifest)
            if any(a.status not in (AssetStatus.UNKNOWN, AssetStatus.OPTIONAL) for a in registry.assets.values()):
                raise ValueError('项目资产索取阶段只列待确认项；资产决定须经独立用户操作')
            doc['assets'] = registry.manifest()
            self._move(doc, State.PROJECT_ASSET_DECISION)
            self._history(doc, 'request_assets')

    def register_image(self, asset_id, paths):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.PROJECT_ASSET_DECISION, State.REVIEW_PROJECT_ASSETS, State.CHECK_SEGMENT_ASSETS)
            registry = AssetRegistry(doc['assets'])
            if asset_id not in registry.assets:
                raise ValueError('请先在资产清单登记该资产')
            asset = registry.assets[asset_id]
            asset.status = AssetStatus.AVAILABLE
            asset.image_paths = self.store.import_images(self.project_id, paths)
            asset.path_or_ref = asset.image_paths[0] if asset.image_paths else None
            asset.visual_review = None
            registry.upsert(asset)
            doc['assets'] = registry.manifest()
            self._history(doc, 'register_image', asset_id=asset_id, source_paths=paths, stored_paths=asset.image_paths)

    def confirm_missing(self, asset_id, user_text, constraints):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.PROJECT_ASSET_DECISION, State.REVIEW_PROJECT_ASSETS, State.CHECK_SEGMENT_ASSETS)
            if not isinstance(user_text, str) or user_text.strip().rstrip('。！!') not in {'没有', '确认没有', '让模型生成'}:
                raise ValueError('只有明确说明没有资产或让模型生成，才可标记模型生成')
            if not constraints:
                raise ValueError('请提供该元素的剧情功能、位置、尺度和风格约束')
            registry = AssetRegistry(doc['assets'])
            if asset_id not in registry.assets:
                raise ValueError('资产未登记')
            registry.confirm_missing(asset_id, constraints=constraints)
            doc['assets'] = registry.manifest()
            self._history(doc, 'confirm_missing', asset_id=asset_id, user_text=user_text, constraints=constraints)

    def close_asset_decision(self):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.PROJECT_ASSET_DECISION)
            self._move(doc, State.REVIEW_PROJECT_ASSETS)
            self._history(doc, 'close_asset_decision')

    def review_image(self, asset_id, review):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.REVIEW_PROJECT_ASSETS, State.CHECK_SEGMENT_ASSETS)
            registry = AssetRegistry(doc['assets'])
            registry.review(asset_id, review)
            doc['assets'] = registry.manifest()
            self._history(doc, 'review_image', asset_id=asset_id, reviewer=review['reviewer'])

    def set_spatial_truth(self, locks):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.REVIEW_PROJECT_ASSETS)
            validate_schema('project_document', {**doc, 'spatial_truth': locks})
            chosen = {}
            registry = AssetRegistry(doc['assets'])
            for lock in locks:
                if lock['priority'] in (1, 2):
                    asset = registry.assets.get(lock['asset_id'])
                    categories = {'blocking'} if lock['priority'] == 1 else {'scene'}
                    if not asset or asset.category not in categories or not asset.visual_review:
                        raise ValueError('高优先级空间真值须来自已实际审阅的 Blocking 或场景参考')
                    if lock['source'] not in asset.visual_review['continuity_anchors'] + asset.visual_review['spatial_clues']:
                        raise ValueError('空间真值来源必须引用实际图片审阅记录')
                elif lock['asset_id'] is not None:
                    raise ValueError('文字设定优先级不得冒充图像资产')
                key = (lock['path'], lock['scope'], lock['segment_id'])
                old = chosen.get(key)
                if old and old['priority'] == lock['priority'] and old['value'] != lock['value']:
                    raise ValueError('同级空间真值冲突，不能自动取舍')
                if old is None or lock['priority'] < old['priority']:
                    chosen[key] = deepcopy(lock)
            doc['spatial_truth'] = list(chosen.values())
            self._history(doc, 'spatial_truth', locks=locks)

    def finish_asset_review(self):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.REVIEW_PROJECT_ASSETS)
            registry = AssetRegistry(doc['assets'])
            unreviewed = [a.asset_id for a in registry.assets.values() if a.status == AssetStatus.AVAILABLE and not a.visual_review]
            if unreviewed:
                raise ValueError(f'尚未实际看图审阅：{unreviewed}')
            # 项目 UNKNOWN 可保留，真正影响某段时在段落资产门询问。
            self._move(doc, State.SEGMENT_SCRIPT)
            self._history(doc, 'finish_asset_review')

    def map_segments(self, mapping):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.SEGMENT_SCRIPT)
            registry = AssetRegistry(doc['assets'])
            doc['segments'] = make_segments(mapping, doc['state']['max_duration_sec'], registry, doc['script'])
            doc['state']['current_segment'] = 1
            self._move(doc, State.CHECK_SEGMENT_ASSETS)
            self._history(doc, 'map_segments')

    def check_segment_assets(self):
        pending = []
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.CHECK_SEGMENT_ASSETS)
            segment = self._current(doc)
            pending = AssetRegistry(doc['assets']).pending(segment['required_assets'])
            if not pending:
                segment['asset_gate_passed'] = True
                segment['asset_snapshot'] = {'assets': [registry_asset.to_dict() for key, registry_asset in AssetRegistry(doc['assets']).assets.items() if key in segment['required_assets']]}
                self._move(doc, State.DIRECTOR_PLAN)
            self._history(doc, 'check_segment_assets', pending=pending)
        return pending

    def reopen_segment_assets(self, reason, additions=None):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.DIRECTOR_PLAN, State.WAIT_USER_APPROVAL, State.GENERATE_SEEDANCE_PROMPT)
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError('返回资产检查必须记录具体原因')
            segment = self._current(doc)
            registry = AssetRegistry(doc['assets'])
            if additions is not None:
                added = AssetRegistry(additions)
                for asset in added.assets.values():
                    if asset.asset_id in registry.assets or asset.status not in (AssetStatus.UNKNOWN, AssetStatus.OPTIONAL):
                        raise ValueError('新增资产只能声明 UNKNOWN / OPTIONAL，不能覆盖旧决定或虚构用户确认')
                    registry.upsert(asset)
                    segment['required_assets'].append(asset.asset_id)
            doc['assets'] = registry.manifest()
            segment.update({'asset_gate_passed': False, 'asset_snapshot': None, 'director_plan': None, 'qc_report': None, 'approval': None, 'director_plan_approved': False, 'final_prompt': None, 'seedance_prompt_generated': False})
            index = doc['state']['current_segment']
            doc['state']['approved_segments'] = [i for i in doc['state']['approved_segments'] if i != index]
            self._move(doc, State.CHECK_SEGMENT_ASSETS)
            self._history(doc, 'reopen_segment_assets', reason=reason, additions=additions)

    def submit_plan(self, plan, user_modification=None, revision_reason=None):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.DIRECTOR_PLAN, State.WAIT_USER_APPROVAL, State.GENERATE_SEEDANCE_PROMPT)
            segment = self._current(doc)
            validate_plan(plan, segment, doc['state']['max_duration_sec'], AssetRegistry(doc['assets']), self._previous(doc), doc['spatial_truth'])
            if plan['qc_passed'] is not False:
                raise ValueError('不得由输入方案自己声明 QC 通过；必须运行 QC 引擎')
            if segment['director_plan'] is not None:
                if segment['qc_report'] and not segment['qc_report']['passed'] and not user_modification and not revision_reason:
                    revision_reason = 'QC 失败后的导演自我修正'
                if not any(isinstance(text, str) and text.strip() for text in (user_modification, revision_reason)):
                    raise ValueError('修改方案必须记录用户修改要求或导演自我修正原因')
            if State(doc['state']['state']) != State.DIRECTOR_PLAN:
                self._move(doc, State.DIRECTOR_PLAN)
            segment.update({'director_plan': deepcopy(plan), 'plan_revision': segment['plan_revision'] + 1, 'qc_report': None, 'approval': None, 'director_plan_approved': False, 'final_prompt': None, 'seedance_prompt_generated': False})
            index = doc['state']['current_segment']
            doc['state']['approved_segments'] = [i for i in doc['state']['approved_segments'] if i != index]
            self._history(doc, 'submit_plan', user_modification=user_modification, revision_reason=revision_reason, plan_revision=segment['plan_revision'], plan_hash=fingerprint(plan), plan=plan)

    def run_qc(self):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.DIRECTOR_PLAN)
            segment = self._current(doc)
            if not segment['director_plan']:
                raise ValueError('还没有当前导演方案')
            self._move(doc, State.HUMAN_FEEL_QC)
            # qc_passed 是引擎管理的输出，不能作为放行依据。
            plan = segment['director_plan']
            report = QCEngine().run(plan, segment, doc['state']['max_duration_sec'], AssetRegistry(doc['assets']), self._previous(doc), doc['spatial_truth'])
            plan['qc_passed'] = report['passed']
            report = QCEngine().run(plan, segment, doc['state']['max_duration_sec'], AssetRegistry(doc['assets']), self._previous(doc), doc['spatial_truth'])
            segment['qc_report'] = report
            self._move(doc, State.WAIT_USER_APPROVAL if report['passed'] else State.DIRECTOR_PLAN, evidence=report)
            self._history(doc, 'run_qc', passed=report['passed'], plan_hash=report['plan_hash'])
        return deepcopy(report)

    def approve(self, user_text, plan_revision):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.WAIT_USER_APPROVAL)
            segment = self._current(doc)
            if type(plan_revision) is not int or plan_revision != segment['plan_revision']:
                raise ValueError('用户确认的是旧方案版本，请确认当前版本')
            if segment['director_plan']['user_decisions']:
                raise ValueError('方案还有待用户决定的问题，须先修改方案并重新 QC')
            state = ProjectState(**doc['state'])
            plan_hash = fingerprint(segment['director_plan'])
            state.approve_current_segment(user_text, plan_hash=plan_hash, qc_report=segment['qc_report'])
            doc['state'] = state.to_dict()
            segment['approval'] = {'user_text': user_text, 'plan_revision': plan_revision, 'plan_hash': plan_hash, 'at': now()}
            segment['director_plan_approved'] = True
            self._history(doc, 'approve', **segment['approval'])

    def generate_prompt(self):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.GENERATE_SEEDANCE_PROMPT)
            segment = self._current(doc)
            prompt = build_prompt(segment, AssetRegistry(doc['assets']), doc['state']['max_duration_sec'])
            rendered = render_prompt(prompt, doc['state']['max_duration_sec'], segment=segment)
            segment.update({'final_prompt': prompt, 'seedance_prompt_generated': True, 'completed': True})
            self._move(doc, State.SEGMENT_COMPLETE)
            self._history(doc, 'generate_prompt', plan_hash=segment['approval']['plan_hash'])
        return rendered

    def next_segment(self):
        with self.store.transaction(self.project_id) as doc:
            self._require(doc, State.SEGMENT_COMPLETE)
            if doc['state']['current_segment'] == len(doc['segments']):
                self._move(doc, State.PROJECT_COMPLETE)
            else:
                self._move(doc, State.NEXT_SEGMENT)
                doc['state']['current_segment'] += 1
                self._move(doc, State.CHECK_SEGMENT_ASSETS)
            self._history(doc, 'next_segment')

    def director_plan(self):
        doc = self.store.load(self.project_id)
        self._require(doc, State.WAIT_USER_APPROVAL, State.GENERATE_SEEDANCE_PROMPT, State.SEGMENT_COMPLETE)
        segment = self._current(doc)
        return render_plan(segment, AssetRegistry(segment['asset_snapshot']))

    def final_prompt(self):
        doc = self.store.load(self.project_id)
        segment = self._current(doc)
        prompt = segment['final_prompt']
        if prompt is None:
            raise ValueError('当前段还没有经过确认生成的 Prompt')
        return render_prompt(prompt, doc['state']['max_duration_sec'], segment=segment)

    def status(self):
        doc = self.store.load(self.project_id)
        pending = AssetRegistry(doc['assets']).pending(self._current(doc)['required_assets']) if doc['segments'] else []
        return {'project_id': self.project_id, 'state': doc['state']['state'], 'current_segment': doc['state']['current_segment'], 'profile': doc['state']['max_duration_sec'], 'primary_action': ACTIONS[doc['state']['state']], 'pending_assets': pending, 'revision': doc['revision'], 'segment_map': [{k: s[k] for k in ('segment_id', 'estimated_duration_sec', 'dramatic_goal', 'start_content', 'end_content')} for s in doc['segments']]}
