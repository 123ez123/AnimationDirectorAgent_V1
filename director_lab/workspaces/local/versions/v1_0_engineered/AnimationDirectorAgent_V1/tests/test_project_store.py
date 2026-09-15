from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from agent_core import ProjectStore, DirectorRuntime
from agent_core.resources import read_text
from tests.support import prepared, plan


class TestProjectStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = ProjectStore(self.tmp.name)

    def test_create_cannot_overwrite(self):
        DirectorRuntime.create(self.store, 'demo')
        with self.assertRaises(ValueError): DirectorRuntime.create(self.store, 'demo')

    def test_path_traversal_rejected(self):
        for name in ['../evil', '/tmp/evil', 'a/b', '']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                DirectorRuntime.create(self.store, name)

    def test_corrupt_qc_hash_rejected(self):
        r = prepared(self.store); r.submit_plan(plan()); r.run_qc()
        path = Path(self.tmp.name) / 'demo.json'
        doc = json.loads(path.read_text()); doc['segments'][0]['director_plan']['shots'][0]['action'] = '修改过的动作'
        path.write_text(json.dumps(doc))
        with self.assertRaises(ValueError): self.store.load('demo')

    def test_fake_approval_rejected(self):
        r = prepared(self.store); r.submit_plan(plan()); r.run_qc()
        path = Path(self.tmp.name) / 'demo.json'; doc = json.loads(path.read_text())
        doc['state']['state'] = 'GENERATE_SEEDANCE_PROMPT'; path.write_text(json.dumps(doc))
        with self.assertRaises(ValueError): self.store.load('demo')

    def test_revision_index_corruption_rejected(self):
        prepared(self.store)
        path = Path(self.tmp.name) / 'demo.json'; doc = json.loads(path.read_text())
        doc['state']['current_segment'] = 4; path.write_text(json.dumps(doc))
        with self.assertRaises(ValueError): self.store.load('demo')

    def test_partial_write_failure_keeps_old_state(self):
        r = prepared(self.store); before = self.store.load('demo')
        with patch('agent_core.project_store.os.replace', side_effect=OSError('模拟磁盘失败')):
            with self.assertRaises(OSError): r.submit_plan(plan())
        self.assertEqual(self.store.load('demo'), before)
        self.assertEqual(list(Path(self.tmp.name).glob('*.tmp')), [])

    def test_transactions_serialize_concurrent_writers(self):
        DirectorRuntime.create(self.store, 'demo')
        def edit(_):
            with self.store.transaction('demo') as doc:
                doc['history'].append({'action': 'parallel-test'})
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(edit, range(16)))
        doc = self.store.load('demo')
        self.assertEqual(doc['revision'], 16)
        self.assertEqual(sum(h['action'] == 'parallel-test' for h in doc['history']), 16)

    def test_hard_config_cannot_be_disabled(self):
        defaults = json.loads(read_text('config/defaults.json'))
        for key, value in defaults.items():
            if value is True:
                bad = deepcopy(defaults); bad[key] = False
                with self.subTest(key=key), self.assertRaises(ValueError):
                    DirectorRuntime.create(self.store, key, config=bad)

    def test_custom_duration_profile_without_methodology_change(self):
        config = json.loads(read_text('config/defaults.json'))
        config['supported_duration_profiles_sec'] += [20]; config['max_duration_sec'] = 20
        r = DirectorRuntime.create(self.store, 'custom', config=config)
        self.assertEqual(r.status()['profile'], 20)

    def test_unknown_config_rejected(self):
        config = json.loads(read_text('config/defaults.json')); config['auto_approve'] = True
        with self.assertRaises(ValueError): DirectorRuntime.create(self.store, 'demo', config=config)

    def test_unknown_json_fields_rejected(self):
        DirectorRuntime.create(self.store, 'demo')
        with self.assertRaises(ValueError):
            with self.store.transaction('demo') as doc: doc['approval_override'] = True

    def test_non_finite_json_rejected(self):
        DirectorRuntime.create(self.store, 'demo')
        path = Path(self.tmp.name) / 'demo.json'
        text = path.read_text().replace('"revision": 0', '"revision": NaN'); path.write_text(text)
        with self.assertRaises(ValueError): self.store.load('demo')

    def test_imported_image_survives_source_delete(self):
        from PIL import Image
        source = Path(self.tmp.name) / 'source.png'; Image.new('RGB', (8, 8), 'yellow').save(source)
        paths = self.store.import_images('demo', [str(source)])
        source.unlink()
        self.assertTrue(Path(paths[0]).exists())
        self.assertIn('_images', paths[0])
