from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest
from agent_core.cli import main
from agent_core import ProjectStore
from tests.support import prepared, plan


class TestCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def call(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = main(['--store', self.tmp.name, *args])
        return result, stdout.getvalue(), stderr.getvalue()

    def test_new_and_status(self):
        result, output, error = self.call('new', 'demo', '--profile', '15')
        self.assertEqual(result, 0, error); self.assertIn('导入完整剧本', output)
        self.assertEqual(self.call('status', 'demo')[0], 0)

    def test_cli_cannot_generate_before_confirmation(self):
        r = prepared(ProjectStore(self.tmp.name)); r.submit_plan(plan()); r.run_qc()
        code, output, error = self.call('generate', 'demo')
        self.assertEqual(code, 2); self.assertIn('不允许', error); self.assertEqual(output, '')
        code, output, error = self.call('approve', 'demo', '--text', '确认', '--revision', '1')
        self.assertEqual(code, 0, error)
        code, output, error = self.call('generate', 'demo')
        self.assertEqual(code, 0, error); self.assertIn('BGM=FORBIDDEN', output)

    def test_rules_include_all_modules(self):
        code, output, error = self.call('rules')
        self.assertEqual(code, 0, error)
        self.assertIn('11 — Visual Reference Strategy', output)
        self.assertIn('Anticipation → Hold → Action → Overshoot → Settle', output)

    def test_missing_file_error_readable(self):
        self.call('new', 'demo')
        code, output, error = self.call('script', 'demo', '/no/file.txt')
        self.assertEqual(code, 2); self.assertIn('操作未完成', error)
