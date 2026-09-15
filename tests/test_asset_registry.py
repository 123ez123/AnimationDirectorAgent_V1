import tempfile
import unittest
from pathlib import Path
from PIL import Image
from agent_core.asset_registry import AssetRegistry, Asset, AssetStatus
from tests.support import manifest


class TestAssetRegistry(unittest.TestCase):
    def test_confirmed_missing_is_not_reasked(self):
        r = AssetRegistry()
        r.confirm_missing('octopus', 'creature')
        self.assertFalse(r.should_reask('octopus'))
        self.assertEqual(r.assets['octopus'].status, AssetStatus.MODEL_GENERATED)

    def test_upsert_cannot_reset_missing(self):
        r = AssetRegistry()
        r.confirm_missing('hero', 'character')
        with self.assertRaises(ValueError):
            r.upsert(Asset('hero', 'character'))
        self.assertFalse(r.should_reask('hero'))

    def test_mutating_read_result_does_not_reset(self):
        r = AssetRegistry()
        r.confirm_missing('hero')
        r.assets['hero'].status = AssetStatus.UNKNOWN
        self.assertFalse(r.should_reask('hero'))

    def test_missing_survives_serialization(self):
        r = AssetRegistry()
        r.confirm_missing('hero')
        self.assertFalse(AssetRegistry(r.manifest()).should_reask('hero'))

    def test_duplicate_ids_rejected(self):
        m = manifest()
        m['assets'].append(m['assets'][0])
        with self.assertRaises(ValueError):
            AssetRegistry(m)

    def test_model_generated_requires_explicit_missing(self):
        r = AssetRegistry()
        with self.assertRaises(ValueError):
            r.upsert(Asset('hero', 'character', AssetStatus.MODEL_GENERATED, generation_constraints=['人物']))

    def test_fake_image_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'fake.png'
            path.write_bytes(b'\x89PNG\r\n\x1a\n' + b'bad')
            with self.assertRaises(ValueError):
                AssetRegistry().upsert(Asset('hero', 'character', AssetStatus.AVAILABLE, image_paths=[str(path)]))

    def test_missing_image_rejected(self):
        with self.assertRaises(ValueError):
            AssetRegistry().upsert(Asset('hero', 'character', AssetStatus.AVAILABLE, image_paths=['/not/a/real/file.png']))

    def test_optional_does_not_block(self):
        r = AssetRegistry({'assets': [Asset('flower', 'prop', AssetStatus.OPTIONAL, critical=False).to_dict()]})
        self.assertEqual(r.pending(['flower']), [])

    def test_unknown_critical_blocks(self):
        self.assertEqual(AssetRegistry(manifest()).pending(['hero']), ['hero'])

    def test_all_asset_categories(self):
        r = AssetRegistry()
        for category in ['character', 'scene', 'prop', 'creature', 'vehicle', 'blocking', 'style', 'special_state']:
            r.upsert(Asset(category, category))
        self.assertEqual(len(r.assets), 8)

    def test_changed_image_requires_new_review(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / 'hero.png'); Image.new('RGB', (8, 8), 'yellow').save(path)
            r = AssetRegistry(); r.upsert(Asset('hero', 'character', AssetStatus.AVAILABLE, image_paths=[path]))
            review = {'visual_identity': ['黄色测试块'], 'spatial_clues': [], 'performance_clues': [], 'continuity_anchors': ['黄色'], 'uncertainties': [], 'reviewer': '测试', 'inspected_paths': [path]}
            r.review('hero', review); self.assertEqual(r.pending(['hero']), [])
            Image.new('RGB', (8, 8), 'blue').save(path)
            self.assertEqual(r.pending(['hero']), ['hero'])

    def test_multiple_images_must_all_be_reviewed(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = [str(Path(directory) / name) for name in ['a.png', 'b.png']]
            for path in paths: Image.new('RGB', (8, 8), 'yellow').save(path)
            r = AssetRegistry(); r.upsert(Asset('hero', 'character', AssetStatus.AVAILABLE, image_paths=paths))
            review = {'visual_identity': ['黄色测试块'], 'spatial_clues': [], 'performance_clues': [], 'continuity_anchors': ['黄色'], 'uncertainties': [], 'reviewer': '测试', 'inspected_paths': paths[:1]}
            with self.assertRaises(ValueError): r.review('hero', review)
