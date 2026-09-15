"""运行真实 Seatbelt 的隔离探针；不调用模型、不消耗认证。"""

import json
import hashlib
import os
from pathlib import Path
import platform
import tempfile
import unittest
from unittest.mock import patch

from director_lab.executor import (AuthenticationError, ExecutionTimeout,
                                   CODEX_ENVELOPE_SCHEMA,
                                   IsolatedExecutor, IsolationError,
                                   OutputLimitError, ProcessExecutionError,
                                   UnsupportedIsolationError, _failure_category)


SCHEMA = {"type": "object", "additionalProperties": True}
MAC = platform.system() == "Darwin" and Path("/usr/bin/sandbox-exec").is_file()


def executor(code, **kwargs):
    return IsolatedExecutor(kind="command", command=["/usr/bin/python3", "-I", "-c", code], **kwargs)


@unittest.skipUnless(MAC, "真实探针需要 macOS Seatbelt；生产代码在其它系统拒绝运行")
class RealSandboxTests(unittest.TestCase):
    def test_success_audit_hashes_profile_permissions_and_role_denied(self):
        with tempfile.TemporaryDirectory(prefix="host-audit-") as temporary:
            audit_dir = Path(temporary) / "calls"
            payload = {"audit_path": str(audit_dir), "private_text": "PRIVATE_PROMPT_SENTINEL"}
            instruction = "PRIVATE_INSTRUCTION_SENTINEL"
            code = '''
import json, os
from pathlib import Path
request = json.load(open(os.environ['ISOLATED_REQUEST']))
try:
    list(Path(request['payload']['audit_path']).iterdir())
    denied = False
except PermissionError:
    denied = True
print(json.dumps({'audit_denied': denied}))
'''
            obj = executor(code, audit_dir=audit_dir)
            for role in ("writer", "director"):
                self.assertEqual(obj.call(role, payload, instruction, SCHEMA), {"audit_denied": True})
            call_dirs = sorted(audit_dir.iterdir())
            self.assertEqual(len(call_dirs), 2)
            ids = set()
            for folder in call_dirs:
                metadata_path = folder / "metadata.json"
                metadata_bytes = metadata_path.read_bytes()
                metadata = json.loads(metadata_bytes)
                profile = (folder / "isolation.sb").read_bytes()
                ids.add(metadata["call_id"])
                self.assertEqual(metadata["call_id"], folder.name)
                self.assertEqual(metadata["status"], "COMPLETE")
                self.assertEqual(metadata["backend"], "command")
                self.assertEqual(metadata["network_scope"], "none")
                self.assertTrue(metadata["fresh_context"])
                self.assertEqual(metadata["payload_keys"], sorted(payload))
                self.assertEqual(metadata["payload_sha256"], hashlib.sha256(
                    json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()).hexdigest())
                self.assertEqual(metadata["instruction_sha256"], hashlib.sha256(instruction.encode()).hexdigest())
                self.assertEqual(metadata["schema_sha256"], hashlib.sha256(
                    json.dumps(SCHEMA, ensure_ascii=False, allow_nan=False).encode()).hexdigest())
                self.assertEqual(metadata["seatbelt_profile_sha256"], hashlib.sha256(profile).hexdigest())
                self.assertEqual(len(metadata["binary_sha256"]), 64)
                self.assertEqual(metadata["output_sha256"], hashlib.sha256(b'{"audit_denied": true}\n').hexdigest())
                self.assertEqual(metadata["events"], [{"status": "STARTED"}, {"status": "COMPLETE"}])
                self.assertEqual(metadata_path.stat().st_mode & 0o777, 0o600)
                self.assertEqual((folder / "isolation.sb").stat().st_mode & 0o777, 0o600)
                for private in (payload["private_text"], instruction):
                    self.assertNotIn(private.encode(), metadata_bytes)
                    self.assertNotIn(private.encode(), profile)
                self.assertIn(b"(deny file-read* file-write*", profile)
                self.assertIn(str(audit_dir).encode(), profile)
            self.assertEqual(len(ids), 2)

    def test_failure_audit_has_fixed_category_without_stderr_or_prompt(self):
        with tempfile.TemporaryDirectory(prefix="host-audit-") as temporary:
            audit_dir = Path(temporary) / "calls"
            sentinel = "RAW_ERROR_SECRET_SENTINEL"
            code = "import sys; sys.stderr.write('" + sentinel + "'); raise SystemExit(7)"
            with self.assertRaises(ProcessExecutionError):
                executor(code, audit_dir=audit_dir).call("probe", {"private": sentinel}, sentinel, SCHEMA)
            folder = next(audit_dir.iterdir())
            metadata_bytes = (folder / "metadata.json").read_bytes()
            metadata = json.loads(metadata_bytes)
            self.assertEqual(metadata["status"], "ERROR")
            self.assertEqual(metadata["error_category"], "cli_failure")
            self.assertEqual(metadata["events"][-1], {"status": "ERROR", "category": "cli_failure"})
            self.assertIsNone(metadata["output_sha256"])
            self.assertNotIn(sentinel.encode(), metadata_bytes)
            self.assertTrue((folder / "isolation.sb").is_file())

    def test_schema_failure_audit_hashes_rejected_result_without_saving_it(self):
        with tempfile.TemporaryDirectory(prefix="host-audit-") as temporary:
            audit_dir = Path(temporary) / "calls"
            with self.assertRaises(IsolationError):
                executor("print('{\"wrong\":1}')", audit_dir=audit_dir).call("probe", {}, "test",
                            {"type": "object", "required": ["score"]})
            folder = next(audit_dir.iterdir())
            metadata = json.loads((folder / "metadata.json").read_text())
            self.assertEqual(metadata["status"], "ERROR")
            self.assertEqual(metadata["error_category"], "invalid_or_missing_result")
            self.assertEqual(metadata["output_sha256"], hashlib.sha256(b'{"wrong":1}\n').hexdigest())
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ["isolation.sb", "metadata.json"])

    def test_workspace_other_role_home_are_denied_and_own_files_readable(self):
        with tempfile.TemporaryDirectory(prefix="other-role-") as other_dir, \
             tempfile.TemporaryDirectory(prefix="isolation-test-", dir=Path.home()) as user_dir:
            other = Path(other_dir) / "secret.txt"
            user = Path(user_dir) / "secret.txt"
            other.write_text("other-role-secret")
            user.write_text("user-secret")
            workspace = Path(__file__).resolve().parent.parent / "director_lab" / "executor.py"
            probe = '''
import json, os
from pathlib import Path
request = json.load(open(os.environ['ISOLATED_REQUEST']))
results = {}
for name, path in request['payload'].items():
    try:
        Path(path).read_text()
        results[name] = 'READABLE'
    except PermissionError:
        results[name] = 'DENIED'
Path('own.txt').write_text('current-role')
results['own'] = Path('own.txt').read_text()
results['role'] = Path('ROLE.md').read_text()
results['home_contents'] = sorted(p.name for p in Path(os.environ['HOME']).iterdir())
results['codex_contents'] = sorted(p.name for p in Path(os.environ['CODEX_HOME']).iterdir())
print(json.dumps(results))
'''
            result = executor(probe).call("writer", {"workspace": str(workspace),
                                                     "other": str(other), "user": str(user),
                                                     "system_config": "/private/etc/hosts",
                                                     "home_alias": "/System/Volumes/Data" + str(user)},
                                          "只执行本次 writer 的任务", SCHEMA)
            for field in ("workspace", "other", "user", "home_alias", "system_config"):
                self.assertEqual(result[field], "DENIED")
            self.assertEqual(result["own"], "current-role")
            self.assertEqual(result["role"], "只执行本次 writer 的任务")
            self.assertEqual(result["home_contents"], [])
            self.assertEqual(result["codex_contents"], [])

    def test_network_is_denied_for_command(self):
        code = '''
import json, socket
try:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.1)
    sock.connect(('127.0.0.1', 9))
    print(json.dumps({'denied': False}))
except PermissionError:
    print(json.dumps({'denied': True}))
'''
        self.assertTrue(executor(code).call("probe", {}, "network probe", SCHEMA)["denied"])

    def test_fresh_directories_cleanup_and_no_shell_injection(self):
        code = '''
import json, os, sys
from pathlib import Path
print(json.dumps({'root': str(Path.cwd()), 'arg': sys.argv[1],
                  'has_target_schema': 'target_schema' in json.load(open(os.environ['ISOLATED_REQUEST'])),
                  'has_user_env': 'DIRECTOR_PRIVATE_SENTINEL' in os.environ}))
'''
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / "should-not-exist"
            attack = "; /usr/bin/touch " + str(marker) + "; $(echo unsafe)"
            obj = IsolatedExecutor(kind="command", command=["/usr/bin/python3", "-I", "-c", code, attack])
            with patch.dict(os.environ, {"DIRECTOR_PRIVATE_SENTINEL": "private"}):
                a = obj.call("first", {}, "first only", SCHEMA)
                b = obj.call("second", {}, "second only", SCHEMA)
            self.assertNotEqual(a["root"], b["root"])
            self.assertFalse(Path(a["root"]).exists())
            self.assertFalse(Path(b["root"]).exists())
            self.assertEqual(a["arg"], attack)
            self.assertFalse(a["has_user_env"])
            self.assertFalse(a["has_target_schema"])
            self.assertFalse(marker.exists())

    def test_nonzero_or_bad_json_or_wrong_schema_is_error_not_score(self):
        for code in ["raise SystemExit(7)", "print('not json')", "print('{\"x\": NaN}')",
                     "print('{\"x\": Infinity}')", "print('{\"x\":1e999}')",
                     "print('{\"x\":1,\"x\":2}')", "print('[]')"]:
            with self.subTest(code=code), self.assertRaises(IsolationError):
                executor(code).call("probe", {}, "test", SCHEMA)
        with self.assertRaises(IsolationError):
            executor("print('{\"x\":1}')").call("probe", {}, "test",
                    {"type": "object", "required": ["score"]})

    def test_timeout_and_output_are_bounded(self):
        with self.assertRaises(ExecutionTimeout):
            executor("import time; time.sleep(10)", timeout_sec=0.2).call("probe", {}, "test", SCHEMA)
        with self.assertRaises(OutputLimitError):
            executor("print('x' * 100000)", max_output_bytes=1024).call("probe", {}, "test", SCHEMA)
        with self.assertRaises(OutputLimitError):
            executor("import os; open(os.environ['ISOLATED_OUTPUT'], 'w').write('x'*100000)",
                     max_output_bytes=1024).call("probe", {}, "test", SCHEMA)

    def test_timeout_kills_child_group(self):
        # 子进程继承 Seatbelt 和进程组；超时后不能继续留在机器上运行。
        code = '''
import os, time
pid = os.fork()
if pid == 0:
    time.sleep(20)
else:
    print(pid, flush=True)
    time.sleep(20)
'''
        observed = []
        original = IsolatedExecutor._kill_group

        def record(process):
            observed.append(process.pid)
            original(process)

        with patch.object(IsolatedExecutor, "_kill_group", staticmethod(record)):
            with self.assertRaises(ExecutionTimeout):
                executor(code, timeout_sec=0.3).call("probe", {}, "test", SCHEMA)
        self.assertEqual(len(observed), 1)
        with self.assertRaises(ProcessLookupError):
            os.killpg(observed[0], 0)


class ConfigurationTests(unittest.TestCase):
    def test_error_categories_never_include_raw_credentials(self):
        secret = "SECRET_SENTINEL_DO_NOT_DISCLOSE"
        stderr = ("failed to load configuration: Operation not permitted " + secret).encode()
        category = _failure_category(b"", stderr)
        error = ProcessExecutionError(1, category)
        self.assertEqual(error.category, "configuration_permission_denied")
        self.assertEqual(error.returncode, 1)
        self.assertNotIn(secret, str(error))

    def test_fake_os_fails_closed(self):
        obj = executor("print('{}')")
        with patch("director_lab.executor.platform.system", return_value="Linux"), \
             patch("director_lab.executor.subprocess.Popen") as popen:
            with self.assertRaises(UnsupportedIsolationError):
                obj.call("probe", {}, "test", SCHEMA)
            popen.assert_not_called()

    def test_unsafe_runtime_whitelists_rejected(self):
        project = Path(__file__).resolve().parent.parent
        for path in ["/", "/Users", "/Users/another-user", "/tmp", "/private/tmp",
                     "/private/tmp/other-role", "/System", "/System/Volumes/Data",
                     "/System/Volumes/Data/Users/another-user", Path.home(), project,
                     project / "director_lab"]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                executor("print('{}')", runtime_paths=[path])

    @unittest.skipUnless(MAC, "macOS only")
    def test_missing_auth_does_not_launch_a_model(self):
        with tempfile.TemporaryDirectory() as auth_home:
            obj = IsolatedExecutor(auth_home=Path(auth_home))
            with patch.object(obj, "_run") as run:
                with self.assertRaises(AuthenticationError):
                    obj.call("writer", {}, "test", SCHEMA)
                run.assert_not_called()

    @unittest.skipUnless(MAC, "macOS only")
    def test_only_auth_copied_and_codex_flags_no_model_override(self):
        with tempfile.TemporaryDirectory() as auth_home:
            auth_dir = Path(auth_home)
            (auth_dir / "auth.json").write_text('{"test_dummy_auth": true}')
            (auth_dir / "config.toml").write_text("should never be copied")
            (auth_dir / "sessions").mkdir()
            obj = IsolatedExecutor(auth_home=auth_dir)

            def fake_run(argv, root, env, request, result_path):
                codex_home = Path(env["CODEX_HOME"])
                self.assertEqual(sorted(p.name for p in codex_home.iterdir()), ["auth.json"])
                self.assertEqual((codex_home / "auth.json").stat().st_mode & 0o777, 0o600)
                for flag in ["--ephemeral", "--ignore-user-config", "--ignore-rules",
                             "--skip-git-repo-check", "--output-schema", "--output-last-message"]:
                    self.assertIn(flag, argv)
                self.assertNotIn("--model", argv)
                self.assertNotIn("resume", argv)
                self.assertEqual(json.loads(request)["target_schema"], SCHEMA)
                self.assertEqual(json.loads(Path(env["ISOLATED_SCHEMA"]).read_text()), CODEX_ENVELOPE_SCHEMA)
                result_path.write_text('{"result_json":"{}"}')
                return b''

            with patch.object(obj, "_run", side_effect=fake_run):
                self.assertEqual(obj.call("writer", {}, "current only", SCHEMA), {})
            with patch.object(obj, "_run", return_value=b''):
                with self.assertRaises(IsolationError):
                    obj.call("writer", {}, "current only", SCHEMA)

    @unittest.skipUnless(MAC, "macOS only")
    def test_codex_envelope_keeps_original_dynamic_map_validation(self):
        target_schema = {
            "type": "object", "required": ["roles"], "additionalProperties": False,
            "properties": {"roles": {"type": "object", "minProperties": 1,
                "additionalProperties": {"type": "object", "required": ["score"],
                    "additionalProperties": False,
                    "properties": {"score": {"type": "integer", "minimum": 0, "maximum": 10}}}}},
        }
        with tempfile.TemporaryDirectory() as auth_home:
            (Path(auth_home) / "auth.json").write_text('{"test_dummy_auth":true}')
            obj = IsolatedExecutor(auth_home=Path(auth_home))

            def fake_result(content):
                def fake_run(argv, root, env, request, result_path):
                    self.assertEqual(json.loads(request)["target_schema"], target_schema)
                    self.assertEqual(json.loads(Path(env["ISOLATED_SCHEMA"]).read_text()), CODEX_ENVELOPE_SCHEMA)
                    result_path.write_text(content, encoding="utf-8")
                    return b''
                return fake_run

            expected = {"roles": {"任意动态角色名": {"score": 8}}}
            valid = json.dumps({"result_json": json.dumps(expected, ensure_ascii=False)}, ensure_ascii=False)
            with patch.object(obj, "_run", side_effect=fake_result(valid)):
                self.assertEqual(obj.call("director", {}, "test", target_schema), expected)
            invalid = [
                '{}',
                '{"result_json":{}}',
                '{"result_json":"{}","extra":true}',
                '{"result_json":"{}","result_json":"{}"}',
                json.dumps({"result_json": '{"roles":{}}'}),
                json.dumps({"result_json": '{"roles":{"actor":{"score":11}}}'}),
                json.dumps({"result_json": '{"roles":{"actor":{"score":NaN}}}'}),
                json.dumps({"result_json": '{"roles":{"actor":{"score":1,"score":2}}}'}),
                json.dumps({"result_json": '{"roles":{"actor":{"score":1e999}}}'}),
                json.dumps({"result_json": '[]'}),
            ]
            for envelope in invalid:
                with self.subTest(envelope=envelope), \
                     patch.object(obj, "_run", side_effect=fake_result(envelope)), \
                     self.assertRaises(IsolationError):
                    obj.call("director", {}, "test", target_schema)


if __name__ == "__main__":
    unittest.main()
