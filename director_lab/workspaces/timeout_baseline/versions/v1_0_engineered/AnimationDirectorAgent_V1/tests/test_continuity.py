import tempfile
import unittest
from agent_core import ProjectStore, DirectorRuntime
from agent_core.validators import validate_continuity
from tests.support import plan, snapshot, mapping, SCRIPT, understanding


class TestContinuity(unittest.TestCase):
    def lock(self, path, value, scope='static', segment_id=None, priority=3, source='用户明确文字设定', asset_id=None):
        return {'path': path, 'value': value, 'scope': scope, 'segment_id': segment_id, 'priority': priority, 'source': source, 'asset_id': asset_id}

    def moved_plan(self):
        p = plan(); p['continuity']['end']['characters']['小林']['position'] = '左侧后退一步'
        p['continuity']['changes'] = [{'path': 'characters.小林.position', 'before': '码头左侧', 'after': '左侧后退一步', 'at_sec': 8, 'shot_id': 'C2', 'reason': '镜头内可见后退一步'}]
        return p

    def test_static_truth_cannot_be_overwritten(self):
        p = plan(); lock = self.lock('scene.box', '正后方')
        with self.assertRaises(ValueError): validate_continuity(p, 12, spatial_truth=[lock])

    def test_initial_blocking_allows_motivated_movement(self):
        p = self.moved_plan(); lock = self.lock('characters.小林.position', '码头左侧', 'initial')
        validate_continuity(p, 12, spatial_truth=[lock])
        next_p = plan(mapping(count=2)[1], p['continuity']['end'])
        validate_continuity(next_p, 12, previous_end=p['continuity']['end'], spatial_truth=[lock])

    def test_segment_specific_truth_applies_to_correct_segment(self):
        p = plan(); lock = self.lock('characters.小林.position', '右侧', 'initial', 'S02')
        validate_continuity(p, 12, spatial_truth=[lock])
        p['segment_id'] = 'S02'
        with self.assertRaises(ValueError): validate_continuity(p, 12, spatial_truth=[lock])

    def test_same_priority_truth_conflict_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            r = DirectorRuntime.create(ProjectStore(directory), 'demo'); r.load_script(SCRIPT); r.record_understanding(understanding()); r.request_assets({'assets': []}); r.close_asset_decision()
            with self.assertRaises(ValueError):
                r.set_spatial_truth([self.lock('scene.box', '左'), self.lock('scene.box', '右')])

    def test_high_priority_requires_real_reviewed_asset(self):
        with tempfile.TemporaryDirectory() as directory:
            r = DirectorRuntime.create(ProjectStore(directory), 'demo'); r.load_script(SCRIPT); r.record_understanding(understanding()); r.request_assets({'assets': []}); r.close_asset_decision()
            with self.assertRaises(ValueError):
                r.set_spatial_truth([self.lock('scene.box', '右后方', priority=1, asset_id='missing')])
