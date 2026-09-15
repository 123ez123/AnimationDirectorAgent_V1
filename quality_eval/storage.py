"""评测记录使用已有事务锁/原子保存原则，不写入核心状态文件的额外字段。"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent


def validate(name, value):
    schema = json.loads((ROOT / 'schemas' / (name + '.schema.json')).read_text(encoding='utf-8'))
    Draft202012Validator.check_schema(schema)
    errors = list(Draft202012Validator(schema).iter_errors(value))
    if errors:
        raise ValueError(f'{name} 记录不符合 Schema：{errors[0].message}')
    # JSON Schema 对 NaN 的处理不统一；保存前统一拒绝非有限数值。
    json.dumps(value, allow_nan=False)


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value):
        raise ValueError('ID 仅允许英文字母、数字、下划线、短横线')
    return value


@contextmanager
def locked(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix('.lock').open('a') as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(file, fcntl.LOCK_UN)


def atomic_write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(value, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write('\n'); file.flush(); os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
