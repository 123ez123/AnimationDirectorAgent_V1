from __future__ import annotations

from dataclasses import dataclass, asdict, field
from enum import Enum
import json
from pathlib import Path
from .validators import validate_schema


class State(str, Enum):
    READ_SCRIPT = 'READ_SCRIPT'
    DIRECTOR_UNDERSTANDING = 'DIRECTOR_UNDERSTANDING'
    REQUEST_PROJECT_ASSETS = 'REQUEST_PROJECT_ASSETS'
    PROJECT_ASSET_DECISION = 'PROJECT_ASSET_DECISION'
    REVIEW_PROJECT_ASSETS = 'REVIEW_PROJECT_ASSETS'
    SEGMENT_SCRIPT = 'SEGMENT_SCRIPT'
    CHECK_SEGMENT_ASSETS = 'CHECK_SEGMENT_ASSETS'
    DIRECTOR_PLAN = 'DIRECTOR_PLAN'
    HUMAN_FEEL_QC = 'HUMAN_FEEL_QC'
    WAIT_USER_APPROVAL = 'WAIT_USER_APPROVAL'
    GENERATE_SEEDANCE_PROMPT = 'GENERATE_SEEDANCE_PROMPT'
    SEGMENT_COMPLETE = 'SEGMENT_COMPLETE'
    NEXT_SEGMENT = 'NEXT_SEGMENT'
    PROJECT_COMPLETE = 'PROJECT_COMPLETE'


ALLOWED = {
    State.READ_SCRIPT: {State.DIRECTOR_UNDERSTANDING},
    State.DIRECTOR_UNDERSTANDING: {State.REQUEST_PROJECT_ASSETS},
    State.REQUEST_PROJECT_ASSETS: {State.PROJECT_ASSET_DECISION},
    State.PROJECT_ASSET_DECISION: {State.REVIEW_PROJECT_ASSETS},
    State.REVIEW_PROJECT_ASSETS: {State.SEGMENT_SCRIPT},
    State.SEGMENT_SCRIPT: {State.CHECK_SEGMENT_ASSETS},
    State.CHECK_SEGMENT_ASSETS: {State.DIRECTOR_PLAN},
    State.DIRECTOR_PLAN: {State.HUMAN_FEEL_QC, State.CHECK_SEGMENT_ASSETS},
    State.HUMAN_FEEL_QC: {State.WAIT_USER_APPROVAL, State.DIRECTOR_PLAN},
    State.WAIT_USER_APPROVAL: {State.GENERATE_SEEDANCE_PROMPT, State.DIRECTOR_PLAN, State.CHECK_SEGMENT_ASSETS},
    State.GENERATE_SEEDANCE_PROMPT: {State.SEGMENT_COMPLETE, State.DIRECTOR_PLAN, State.CHECK_SEGMENT_ASSETS},
    State.SEGMENT_COMPLETE: {State.NEXT_SEGMENT, State.PROJECT_COMPLETE},
    State.NEXT_SEGMENT: {State.CHECK_SEGMENT_ASSETS},
    State.PROJECT_COMPLETE: set(),
}

APPROVAL_PHRASES = {'确认', '可以', '就这样拍', '继续生成提示词'}


def explicit_confirmation(text):
    # 只接受完整明确指令，不用子串匹配；“不可以”“确认，但修改一下”均不能放行。
    return isinstance(text, str) and text.strip().rstrip('。！!') in APPROVAL_PHRASES


@dataclass
class ProjectState:
    project_id: str
    state: State = State.READ_SCRIPT
    current_segment: int | None = None
    approved_segments: list[int] = field(default_factory=list)
    max_duration_sec: int = 30
    notes: str = ''
    _approval_authorized: bool = field(default=False, init=False, repr=False)

    def __post_init__(self):
        self.state = State(self.state)
        validate_schema('project_state', self.to_dict())

    def transition(self, next_state, *, evidence=None):
        next_state = State(next_state)
        if next_state not in ALLOWED[self.state]:
            raise ValueError(f'非法状态转换：{self.state.value} → {next_state.value}')
        if next_state == State.WAIT_USER_APPROVAL:
            if not evidence or evidence.get('passed') is not True or not evidence.get('plan_hash'):
                raise ValueError('提交用户前必须有当前方案的真实 QC 通过记录')
        if next_state == State.GENERATE_SEEDANCE_PROMPT and not self._approval_authorized:
            raise ValueError('普通状态转换不能跳过用户明确确认')
        self.state = next_state
        self._approval_authorized = False

    def approve_current_segment(self, user_text=None, *, plan_hash=None, qc_report=None):
        if self.state != State.WAIT_USER_APPROVAL or self.current_segment is None:
            raise ValueError('只能确认当前等待审核的段落')
        if not explicit_confirmation(user_text):
            raise ValueError('必须明确确认；讨论或修改不等于确认')
        if not plan_hash or not qc_report or qc_report.get('passed') is not True or qc_report.get('plan_hash') != plan_hash:
            raise ValueError('必须确认已通过 QC 的相同方案版本')
        self._approval_authorized = True
        self.transition(State.GENERATE_SEEDANCE_PROMPT)
        if self.current_segment not in self.approved_segments:
            self.approved_segments.append(self.current_segment)

    def to_dict(self):
        payload = asdict(self)
        payload.pop('_approval_authorized')
        payload['state'] = self.state.value
        return payload

    def to_json(self, path):
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding='utf-8')

    @classmethod
    def from_json(cls, path):
        return cls(**json.loads(Path(path).read_text(encoding='utf-8')))
