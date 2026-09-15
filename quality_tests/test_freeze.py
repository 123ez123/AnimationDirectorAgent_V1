from pathlib import Path
import tempfile
import unittest
from quality_eval.freeze import ROOT,verify,rollback


class TestFreeze(unittest.TestCase):
    def test_all_92_existing_files_unchanged(self):
        self.assertEqual(len(verify(working_root=ROOT)['files']),92)
    def test_full_rollback_to_new_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'restored'
            restored=rollback(target)
            self.assertTrue((restored/'agent_core/runtime.py').exists())
            self.assertTrue((restored/'dist/animation_director_agent-1.1.0-py3-none-any.whl').exists())
            verify(working_root=restored)
    def test_rollback_never_overwrites_existing_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):rollback(directory)
