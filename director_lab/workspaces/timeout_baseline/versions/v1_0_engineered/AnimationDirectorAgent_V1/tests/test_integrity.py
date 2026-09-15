import json
from pathlib import Path
import re
import unittest
import hashlib
from agent_core.qc import rules
from agent_core.resources import ROOT
from agent_core.validators import schema_validator


class TestIntegrity(unittest.TestCase):
    def test_qc_rules_cover_original_checklist_exactly(self):
        lines = (ROOT / 'modules/09_QC_CHECKLIST.md').read_text().splitlines()
        expected = [(i, line[6:]) for i, line in enumerate(lines, 1) if line.startswith('- [ ] ')]
        actual = [(int(r['source'].split(':')[-1]), r['question']) for r in rules()]
        self.assertEqual(actual, expected)
        self.assertTrue(all(r['critical'] for r in rules()))

    def test_all_schema_definitions_valid_and_refs_exist(self):
        names = {p.name for p in (ROOT / 'schemas').glob('*.json')}
        for name in names:
            schema_validator(name.removesuffix('.schema.json'))
            source = (ROOT / 'schemas' / name).read_text()
            for ref in re.findall(r'"\$ref":\s*"([^"#]+)"', source):
                self.assertIn(ref, names)

    def test_document_file_references_resolve(self):
        for name in ['AGENT.md', 'CODEX_HANDOFF.md']:
            source = (ROOT / name).read_text()
            for path in re.findall(r'`((?:modules|config|schemas|prompts|agent_core|tests)/[^`]+)`', source):
                self.assertTrue(list(ROOT.glob(path)), path)

    def test_original_director_methodology_unchanged(self):
        # 原始 zip 的指纹已记录在审计清单，换电脑后也能验证，不依赖上传目录。
        audit = json.loads((ROOT / 'tests/original_file_audit.json').read_text())
        originals = {entry['path']: entry['original_sha256'] for entry in audit['files']}
        paths = ['AGENT.md', 'CODEX_HANDOFF.md', 'config/defaults.json'] + [str(p.relative_to(ROOT)) for p in (ROOT / 'modules').glob('*.md')]
        for path in paths:
            self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), originals[path], path)

    def test_bundled_resources_exact(self):
        from tools.bundle_resources import bundle
        bundle(check=True)
