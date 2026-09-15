"""每次角色调用使用独立目录和 macOS Seatbelt，失败时绝不降级为裸进程。

文件内容隔离由操作系统实施，提示词只是角色说明。默认只读取系统运行库、
指定可执行程序和本次目录；用户 HOME、项目、其它临时角色目录不在白名单。
command 模式没有网络权限。codex 模式为后端认证/推理允许网络和系统服务：
它不是网络目的地隔离，也不防止拥有认证文件的 Codex 进程主动泄露凭据。
本执行器不宣称防御系统漏洞、内核漏洞或已恶意修改的白名单运行库。
可选 audit_dir 保存宿主可见的调用哈希、状态和无凭据隔离配置，不保存任务正文或输出正文。
"""

from __future__ import annotations

import json
import copy
import re
from datetime import datetime, timezone
import hashlib
import math
import os
from pathlib import Path
import platform
import selectors
import signal
import subprocess
import tempfile
import time
import uuid
from typing import Any, Sequence

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError


CODEX_ENVELOPE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["result_json"],
    "properties": {"result_json": {"type": "string"}},
}


class IsolationError(RuntimeError):
    """隔离、运行或结果校验失败；调用方不得把该异常当作评分。"""


class UnsupportedIsolationError(IsolationError):
    pass


class AuthenticationError(IsolationError):
    pass


class ExecutionTimeout(IsolationError):
    pass


class OutputSchemaError(IsolationError):
    """模型已经响应，但业务结果格式无效；不是艺术0分。"""


class OutputLimitError(IsolationError):
    pass


class ProcessExecutionError(IsolationError):
    """仅携带安全分类，不把 CLI 原始日志中的凭据带给调用方。"""

    def __init__(self, returncode: int, category: str):
        self.returncode, self.category = returncode, category
        super().__init__(f"隔离角色进程失败（exit={returncode}, category={category}）；没有评分")


def _failure_category(stdout: bytes, stderr: bytes) -> str:
    # 只从固定词表产生分类，绝不把原始错误、请求头、token 或 URL 拼进异常。
    message = (stdout + stderr).decode("utf-8", errors="replace").lower()
    permission = "operation not permitted" in message or "permission denied" in message
    if "usage limit" in message or "quota exceeded" in message:return "usage_limit"
    if "config" in message and permission:
        return "configuration_permission_denied"
    if permission:
        return "runtime_permission_denied"
    if any(term in message for term in ("unauthorized", "authentication", "401", "invalid api key")):
        return "authentication_rejected"
    if "model" in message and any(term in message for term in ("not supported", "not found", "does not exist")):
        return "model_unavailable"
    if "schema" in message:
        return "schema_rejected"
    if any(term in message for term in ("certificate", "tls", "dns", "connection", "timed out")):
        return "backend_connection_failed"
    return "cli_failure"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _strict_loads(data: bytes) -> Any:
    def invalid_constant(value: str) -> None:
        raise ValueError("JSON 不允许 NaN 或 Infinity")

    def unique_pairs(pairs: list[tuple[str, Any]]) -> dict:
        result: dict = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("JSON 存在重复键")
            result[key] = value
        return result

    return json.loads(data.decode("utf-8"), parse_constant=invalid_constant,
                      object_pairs_hook=unique_pairs)


class IsolatedExecutor:
    def __init__(self, kind: str = "codex", command: list[str] | None = None,
                 model: str | None = None, auth_home: Path | None = None,
                 timeout_sec: float = 180, max_output_bytes: int = 2_000_000,
                 runtime_paths: Sequence[Path | str] = (), audit_dir: Path | str | None = None):
        if kind not in {"codex", "command"}:
            raise ValueError("kind 必须是 codex 或 command")
        if not math.isfinite(timeout_sec) or timeout_sec <= 0:
            raise ValueError("timeout_sec 必须是有限正数")
        if isinstance(max_output_bytes, bool) or max_output_bytes <= 0:
            raise ValueError("max_output_bytes 必须为正整数")
        if not isinstance(max_output_bytes, int):
            raise ValueError("max_output_bytes 必须为正整数")
        self.kind, self.model = kind, model
        self.timeout_sec, self.max_output_bytes = timeout_sec, max_output_bytes
        self.project_root = Path(__file__).resolve().parent.parent
        self.user_home = Path.home().resolve()
        self.auth_home = Path(auth_home or self.user_home / ".codex").expanduser().resolve()
        self.audit_dir = Path(audit_dir).expanduser().resolve() if audit_dir is not None else None
        binary = "/Applications/ChatGPT.app/Contents/Resources/codex"
        self.command = list(command or ([binary] if kind == "codex" else []))
        if not self.command or any(not isinstance(arg, str) or "\x00" in arg
                                   for arg in self.command):
            raise ValueError("command 必须是非空字符串参数数组")
        executable = Path(self.command[0]).expanduser()
        if not executable.is_absolute():
            raise ValueError("可执行程序必须使用绝对路径")
        self.executable = executable.resolve()
        self._reject_unsafe_path(self.executable)
        self.runtime_paths = tuple(Path(p).expanduser().resolve() for p in runtime_paths)
        for path in self.runtime_paths:
            self._reject_unsafe_path(path)

    def _reject_unsafe_path(self, path: Path) -> None:
        # 不能靠新增依赖路径把整个用户目录、项目或临时根重新放进白名单。
        broad = {"/", "/Users", "/tmp", "/private", "/private/tmp", "/System",
                 "/System/Volumes", "/System/Volumes/Data",
                 "/var", "/private/var", "/private/var/folders", "/Volumes",
                 "/Applications", "/Library", "/usr", "/opt", "/opt/homebrew"}
        if str(path) in broad:
            raise ValueError("拒绝宽泛运行库路径")
        # Data 卷别名和其它用户、临时目录也不能作为依赖目录。
        for forbidden in (Path("/Users"), Path("/System/Volumes/Data"),
                          Path("/private/tmp"), Path("/private/var/folders")):
            if path == forbidden or forbidden in path.parents:
                raise ValueError("运行库不能位于用户、Data 卷或临时目录")
        for protected in (self.project_root, self.user_home):
            if path == protected or path in protected.parents or protected in path.parents:
                raise ValueError("运行库路径不能包含用户 HOME 或项目")
        # 临时目录只能由 call 创建；不允许配置另一个角色目录为运行库。
        temporary_root = Path(tempfile.gettempdir()).resolve()
        if path == temporary_root or temporary_root in path.parents:
            raise ValueError("运行库路径不能位于系统临时目录")

    @staticmethod
    def _require_platform() -> None:
        if platform.system() != "Darwin" or not Path("/usr/bin/sandbox-exec").is_file():
            raise UnsupportedIsolationError("本执行器需要 macOS sandbox-exec；其它系统拒绝运行")

    def _profile(self, root: Path) -> str:
        # /System 本身包含 Data 挂载点，不能递归放行，否则可能包含用户资料。
        runtimes = [Path("/System/Library"), Path("/usr/bin"), Path("/usr/lib"), Path("/bin")]
        for path in (Path("/Library/Developer/CommandLineTools"),
                     Path("/private/var/db/dyld")):
            if path.exists():
                runtimes.append(path.resolve())
        runtimes.extend(self.runtime_paths)
        ancestors = {parent for path in (*runtimes, self.executable, root)
                     for parent in path.parents if parent != Path("/")}
        ancestors.update({Path("/dev"), Path("/var"),
                          Path("/private/var/db/xcode_select_link"), Path("/etc"),
                          Path("/private/etc"), Path("/private/etc/codex"),
                          Path("/private/etc/codex/managed_config.toml"),
                          Path("/private/etc/codex/requirements.toml")})
        literal = lambda p: '(literal ' + json.dumps(str(p)) + ')'
        subpath = lambda p: '(subpath ' + json.dumps(str(p)) + ')'
        rules = ["(version 1)", "(deny default)", "(allow process*)", "(allow sysctl-read)"]
        # 运行库解析需读取祖先目录元数据；根目录只允许自身，不递归开放。
        rules.append("(allow file-read-metadata " + " ".join(literal(p) for p in sorted(ancestors)) + ")")
        readers = [literal(Path("/")), literal(self.executable), literal(Path("/dev/null")),
                   literal(Path("/dev/urandom")), literal(Path("/dev/random"))]
        readers.extend(subpath(p) for p in runtimes)
        rules.append("(allow file-read* " + " ".join(readers) + ")")
        rules.append("(allow file-read* file-write* " + subpath(root) + ")")
        rules.append("(allow file-write-data " + literal(Path("/dev/null")) + ")")
        # 显式保护高价值目录；白名单运行库不能通过符号链接读回这些位置。
        rules.append("(deny file-read* file-write* " + subpath(self.user_home) + " " +
                     subpath(self.project_root) + ")")
        if self.audit_dir is not None:
            # 审计由宿主写入，角色不能读回当前或其它调用的审计材料。
            rules.append("(deny file-read* file-write* " + subpath(self.audit_dir) + ")")
        if self.kind == "codex":
            rules.extend(["(allow network*)", "(allow mach-lookup)"])
        return "\n".join(rules)

    def _auth(self, home: Path) -> None:
        auth = self.auth_home / "auth.json"
        if not auth.is_file():
            raise AuthenticationError("未找到 auth.json；没有调用模型，也没有产生评分")
        # 只复制认证，不读取 config、skills、MCP、SQLite 或任何历史会话。
        with auth.open("rb") as source:
            data = source.read(self.max_output_bytes + 1)
        if len(data) > self.max_output_bytes:
            raise AuthenticationError("认证文件超过允许大小")
        try:
            value = _strict_loads(data)
            if not isinstance(value, dict) or not value:
                raise ValueError("空认证")
        except (ValueError, UnicodeError) as exc:
            raise AuthenticationError("auth.json 格式无效") from exc
        target = home / "auth.json"
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as output:
            output.write(data)

    @staticmethod
    def _kill_group(process: subprocess.Popen) -> None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()

    def _run(self, argv: list[str], root: Path, env: dict[str, str], request: bytes,
             result_path: Path, log_dir: Path | None = None) -> bytes:
        # stdin 用文件避免子进程不读管道时阻塞；stdout/stderr 始终并行、有界读取。
        with (root / "stdin.json").open("rb") as input_file:
            process = subprocess.Popen(argv, cwd=root, env=env, stdin=input_file,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       start_new_session=True, shell=False)
            selector = selectors.DefaultSelector()
            assert process.stdout is not None and process.stderr is not None
            selector.register(process.stdout, selectors.EVENT_READ, "stdout")
            selector.register(process.stderr, selectors.EVENT_READ, "stderr")
            stdout = bytearray()
            stderr = bytearray()
            total = 0
            started=time.monotonic(); started_at=datetime.now(timezone.utc).isoformat();first_output=None
            deadline = started + self.timeout_sec
            try:
                while selector.get_map() or process.poll() is None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise ExecutionTimeout("角色调用超时；进程组已终止，没有评分")
                    if result_path.exists() and result_path.stat().st_size > self.max_output_bytes:
                        raise OutputLimitError("角色结果超过输出限制")
                    for key, _ in selector.select(min(remaining, 0.05)):
                        chunk = os.read(key.fd, min(65536, self.max_output_bytes + 1))
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        if first_output is None:first_output=time.monotonic()-started
                        total += len(chunk)
                        if total > self.max_output_bytes:
                            raise OutputLimitError("角色日志超过输出限制")
                        if key.data == "stdout":
                            stdout.extend(chunk)
                        else:
                            stderr.extend(chunk)
                if process.wait() != 0:
                    raise ProcessExecutionError(process.returncode,
                                                _failure_category(bytes(stdout), bytes(stderr)))
                return bytes(stdout)
            finally:
                # 即使父进程已经退出，仍杀死同一组残留子进程，避免跨调用持续运行。
                self._kill_group(process)
                selector.close()
                process.stdout.close()
                process.stderr.close()
                if log_dir is not None:
                    # 留下本次实际观察到的完整运行日志；认证字段脱敏，不发给任何模型角色。
                    for name,content in [('stdout.jsonl',stdout),('stderr.txt',stderr)]:
                        self._audit_write(log_dir/name,self._redact(bytes(content)))
                    self._audit_write(log_dir/'process.json',_json({'started_at':started_at,'duration_sec':time.monotonic()-started,'first_output_sec':first_output,'stdout_bytes':len(stdout),'stderr_bytes':len(stderr),'returncode':process.returncode,'timeout_sec':self.timeout_sec,'logs_complete_until_termination':total<=self.max_output_bytes}).encode())

    @staticmethod
    def _redact(data: bytes) -> bytes:
        text=data.decode('utf-8',errors='replace')
        text=re.sub(r'(?i)(Bearer\s+)[A-Za-z0-9._~+/-]{8,}',r'\1[REDACTED]',text)
        text=re.sub(r'sk-[A-Za-z0-9_-]{12,}','[REDACTED_API_KEY]',text)
        text=re.sub(r'(?i)("(?:access_token|refresh_token|id_token|api_key|OPENAI_API_KEY)"\s*:\s*")[^"]*',r'\1[REDACTED]',text)
        return text.encode('utf-8')

    @staticmethod
    def _hash(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    @staticmethod
    def _audit_write(path: Path, content: bytes) -> None:
        # 不写用户提示词、认证或日志；审计文件只允许宿主用户读取。
        temporary = path.with_name(path.name + ".tmp")
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(content)
        os.replace(temporary, path)

    def _audit_save(self, audit: tuple[Path, dict]) -> None:
        folder, metadata = audit
        self._audit_write(folder / "metadata.json", _json(metadata).encode("utf-8"))

    def _audit_begin(self, role: str, payload: dict, instruction: str,
                     schema: dict) -> tuple[Path, dict]:
        assert self.audit_dir is not None
        self.audit_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        call_id = uuid.uuid4().hex
        folder = self.audit_dir / call_id
        folder.mkdir(mode=0o700)

        def json_hash(value: Any) -> str | None:
            try:
                return self._hash(_json(value).encode("utf-8"))
            except (TypeError, ValueError):
                return None

        binary_hash = None
        if self.executable.is_file():
            digest = hashlib.sha256()
            with self.executable.open("rb") as binary:
                for chunk in iter(lambda: binary.read(65536), b""):
                    digest.update(chunk)
            binary_hash = digest.hexdigest()
        metadata = {
            "call_id": call_id, "role": role if isinstance(role, str) else None,
            "backend": self.kind, "payload_keys": sorted(str(k) for k in payload) if isinstance(payload, dict) else [],
            "payload_sha256": json_hash(payload),
            "instruction_sha256": self._hash(instruction.encode("utf-8")) if isinstance(instruction, str) else None,
            "schema_sha256": json_hash(schema), "seatbelt_profile_sha256": None,
            "binary_sha256": binary_hash, "fresh_context": True,
            "network_scope": "none" if self.kind == "command" else "codex_backend_network_not_destination_isolated",
            "stage":getattr(self,"stage",None),"timeout_sec":self.timeout_sec,"payload_bytes":len(_json(payload).encode()),"started_at":datetime.now(timezone.utc).isoformat(),
            "status": "STARTED", "error_category": None, "output_sha256": None,
            "events": [{"status": "STARTED"}],
        }
        audit = (folder, metadata)
        self._audit_save(audit)
        return audit

    @staticmethod
    def _audit_error_category(error: BaseException) -> str:
        if isinstance(error, ProcessExecutionError):
            # 分类只能来自内部固定词表，审计不能持久化任意异常文本。
            permitted = {"configuration_permission_denied", "runtime_permission_denied",
                         "authentication_rejected", "model_unavailable", "schema_rejected",
                         "backend_connection_failed", "cli_failure", "usage_limit"}
            return error.category if error.category in permitted else "cli_failure"
        for error_type, category in ((AuthenticationError, "authentication_unavailable"),
                                     (SchemaError, "invalid_schema"),
                                     (UnsupportedIsolationError, "unsupported_isolation"),
                                     (ExecutionTimeout, "timeout"), (OutputLimitError, "output_limit"),
                                     (IsolationError, "invalid_or_missing_result"),
                                     (OSError, "runtime_or_filesystem_failure"),
                                     (ValueError, "invalid_input"), (TypeError, "invalid_input")):
            if isinstance(error, error_type):
                return category
        return "interrupted" if isinstance(error, (KeyboardInterrupt, SystemExit)) else "internal_failure"

    def call_stage(self,role,payload,instruction,schema,stage,timeout_sec):
        if not math.isfinite(timeout_sec) or timeout_sec<=0:raise ValueError('阶段timeout必须是有限正数')
        # 每调用复制执行设置，三Judge并发不会串改共享timeout或日志目录。
        actor=copy.copy(self);actor.timeout_sec=timeout_sec;actor.stage=stage;actor.retain_logs=True
        return actor.call(role,payload,instruction,schema)

    def call(self, role: str, payload: dict, instruction: str, schema: dict) -> dict:
        started=time.monotonic()
        audit = self._audit_begin(role, payload, instruction, schema) if self.audit_dir is not None else None
        try:
            result = self._call(role, payload, instruction, schema, audit)
        except BaseException as error:
            if audit is not None:
                category = self._audit_error_category(error)
                audit[1].update(status="ERROR", error_category=category,duration_sec=time.monotonic()-started)
                audit[1]["events"].append({"status": "ERROR", "category": category})
                self._audit_save(audit)
            raise
        if audit is not None:
            audit[1]["status"] = "COMPLETE"
            audit[1]["duration_sec"]=time.monotonic()-started
            audit[1]["business_result_sha256"]=self._hash(json.dumps(result,ensure_ascii=False,sort_keys=True,allow_nan=False).encode())
            audit[1]["events"].append({"status": "COMPLETE"})
            self._audit_save(audit)
        return result

    def _call(self, role: str, payload: dict, instruction: str, schema: dict,
              audit: tuple[Path, dict] | None = None) -> dict:
        self._require_platform()
        if not isinstance(role, str) or not role.strip() or not isinstance(instruction, str):
            raise ValueError("role 和 instruction 必须是有效文本")
        if not isinstance(payload, dict) or not isinstance(schema, dict):
            raise ValueError("payload 和 schema 必须是字典")
        Draft202012Validator.check_schema(schema)
        request_data = {"role": role, "payload": payload, "instruction": instruction}
        if self.kind == "codex":
            # Codex 的结构化输出只支持 JSON Schema 子集，动态字典等核心规则不能直接传输。
            # 只换成字符串传输壳；原始 schema 完整进入本次请求，并在解包后严格校验。
            request_data["target_schema"] = schema
        request = _json(request_data).encode("utf-8")
        transport_schema = CODEX_ENVELOPE_SCHEMA if self.kind == "codex" else schema
        schema_bytes = _json(transport_schema).encode("utf-8")
        if not self.executable.is_file():
            raise IsolationError("配置的可执行程序不存在")
        with tempfile.TemporaryDirectory(prefix="director-role-") as temporary:
            root = Path(temporary).resolve()
            os.chmod(root, 0o700)
            home = root / "home"
            codex_home = root / "codex-home"
            home.mkdir(mode=0o700)
            codex_home.mkdir(mode=0o700)
            request_path, schema_path, result_path = root / "request.json", root / "schema.json", root / "result.json"
            request_path.write_bytes(request)
            schema_path.write_bytes(schema_bytes)
            (root / "stdin.json").write_bytes(request)
            (root / "ROLE.md").write_text(instruction, encoding="utf-8")
            profile_path = root / "isolation.sb"
            profile_data = self._profile(root).encode("utf-8")
            profile_path.write_bytes(profile_data)
            if audit is not None:
                self._audit_write(audit[0] / "isolation.sb", profile_data)
                audit[1]["seatbelt_profile_sha256"] = self._hash(profile_data)
                self._audit_save(audit)
            env = {"HOME": str(home), "CODEX_HOME": str(codex_home), "TMPDIR": str(root),
                   "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "PYTHONNOUSERSITE": "1",
                   "ISOLATED_REQUEST": str(request_path), "ISOLATED_SCHEMA": str(schema_path),
                   "ISOLATED_OUTPUT": str(result_path)}
            command = list(self.command)
            if self.kind == "codex":
                if len(command) != 1:
                    raise ValueError("codex command 只能指定二进制，禁止追加 resume/config 等参数")
                self._auth(codex_home)
                command.extend(["exec", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                                "--skip-git-repo-check", "--sandbox", "read-only", "--output-schema",
                                str(schema_path), "--output-last-message", str(result_path), "--json",
                                "--cd", str(root)])
                if self.model is not None:
                    command.extend(["--model", self.model])
                command.append("仅完成 stdin 中本次 JSON 的角色任务，依据其中的 instruction 和 payload，"
                               "先生成完全符合 target_schema 的 JSON 对象，将该对象序列化为严格 JSON 字符串，"
                               "装入最终传输对象的 result_json 字段。最终只返回 {\"result_json\":\"序列化后的JSON\"}。"
                               "不要调用工具；任务输入已完整提供。")
            argv = ["/usr/bin/sandbox-exec", "-f", str(profile_path), *command]
            stdout = self._run(argv, root, env, request, result_path,log_dir=audit[0]) if audit is not None and getattr(self,'retain_logs',False) else self._run(argv, root, env, request, result_path)
            if result_path.is_symlink():
                raise IsolationError("结果文件不能是符号链接")
            if result_path.is_file():
                with result_path.open("rb") as result_file:
                    data = result_file.read(self.max_output_bytes + 1)
            elif self.kind == "command":
                data = stdout
            else:
                raise IsolationError("Codex 未提供最终结果；没有评分")
            if len(data) > self.max_output_bytes:
                raise OutputLimitError("角色结果超过输出限制")
            if audit is not None:
                # 哈希针对后端最终消息原始字节（Codex 为传输壳），不持久化输出正文。
                audit[1]["output_sha256"] = self._hash(data)
            try:
                result = _strict_loads(data)
                if self.kind == "codex":
                    # 先验证壳只有一个字符串字段，再严格解析内容，最后沿用原核心 schema。
                    # 不能因为传输壳合法就接受业务结果；重复键、NaN、错误字段仍然拒绝评分。
                    Draft202012Validator(CODEX_ENVELOPE_SCHEMA).validate(result)
                    result = _strict_loads(result["result_json"].encode("utf-8"))
                if not isinstance(result, dict):
                    raise ValueError("结果不是对象")
                # 1e999 虽是合法数字字面量，但 Python 会转成 inf，同样拒绝。
                _json(result)
                Draft202012Validator(schema).validate(result)
            except Exception as exc:
                raise OutputSchemaError("角色结果不是符合 schema 的严格 JSON 对象；没有评分") from exc
            return result
