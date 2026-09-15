import tempfile
import unittest
from pathlib import Path
from agent_core.state_machine import ProjectState, State, ALLOWED


class TestStateMachine(unittest.TestCase):
    def test_cannot_skip_approval(self):
        p = ProjectState('demo', state=State.DIRECTOR_PLAN)
        with self.assertRaises(ValueError):
            p.transition(State.GENERATE_SEEDANCE_PROMPT)

    def test_plain_transition_cannot_bypass_wait_gate(self):
        p = ProjectState('demo', state=State.WAIT_USER_APPROVAL, current_segment=1)
        with self.assertRaises(ValueError):
            p.transition(State.GENERATE_SEEDANCE_PROMPT)

    def test_approval_gate(self):
        p = ProjectState('demo', state=State.WAIT_USER_APPROVAL, current_segment=1)
        p.approve_current_segment('确认', plan_hash='abc', qc_report={'passed': True, 'plan_hash': 'abc'})
        self.assertEqual(p.state, State.GENERATE_SEEDANCE_PROMPT)
        self.assertIn(1, p.approved_segments)

    def test_no_argument_is_not_confirmation(self):
        p = ProjectState('demo', state=State.WAIT_USER_APPROVAL, current_segment=1)
        with self.assertRaises(ValueError):
            p.approve_current_segment()

    def test_wait_requires_qc(self):
        p = ProjectState('demo', state=State.HUMAN_FEEL_QC)
        with self.assertRaises(ValueError):
            p.transition(State.WAIT_USER_APPROVAL)

    def test_all_illegal_edges(self):
        for initial in State:
            for target in State:
                if target not in ALLOWED[initial]:
                    with self.subTest(initial=initial, target=target):
                        with self.assertRaises(ValueError):
                            ProjectState('demo', state=initial).transition(target)

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            p = ProjectState('demo', max_duration_sec=15)
            path = Path(directory) / 'state.json'
            p.to_json(path)
            self.assertEqual(ProjectState.from_json(path).to_dict(), p.to_dict())
