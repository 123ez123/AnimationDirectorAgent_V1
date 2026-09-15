from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import fcntl
import hashlib
import json
import os
import re
import tempfile
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
DIMENSIONS = ('performance','expression_subtext','cinematography','timing','human_feel','continuity')
JUDGES = ('performance_judge','cinematography_judge','human_feel_judge')

def digest(value):
    data=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()
    return hashlib.sha256(data).hexdigest()

def read(path):
    # 重复键会让人看到的审批字段和程序读取的字段不同，必须直接拒绝。
    def unique(pairs):
        obj={}
        for key,value in pairs:
            if key in obj:raise ValueError('JSON存在重复键')
            obj[key]=value
        return obj
    return json.loads(Path(path).read_text(encoding='utf-8'),object_pairs_hook=unique,parse_constant=lambda x: (_ for _ in ()).throw(ValueError('禁止非有限数值')))

def stamp():return datetime.now(timezone.utc).isoformat()

def ident(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',value):raise ValueError('非法ID')
    return value

def write(path,value,exclusive=False):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    data=json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    if exclusive:
        with path.open('x',encoding='utf-8') as f:f.write(data);f.flush();os.fsync(f.fileno())
        return
    name=None
    try:
        with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False,encoding='utf-8') as f:
            name=f.name;f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if name and Path(name).exists():Path(name).unlink()

@contextmanager
def lock(path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        try:yield
        finally:fcntl.flock(f,fcntl.LOCK_UN)

def validate(name,obj):
    schema=read(ROOT/'schemas'/(name+'.schema.json'))
    Draft202012Validator(schema).validate(obj)
    json.dumps(obj,allow_nan=False)
    return obj

def pointer(obj,ref):
    if not isinstance(ref,str) or not ref.startswith('/'):raise ValueError('证据必须使用JSONPointer')
    try:
        for token in ref[1:].split('/'):
            key=token.replace('~1','/').replace('~0','~')
            obj=obj[int(key)] if isinstance(obj,list) else obj[key]
    except (KeyError,IndexError,ValueError,TypeError):raise ValueError('证据引用不存在：'+ref) from None
    if obj in (None,'',[],{}):raise ValueError('证据引用为空')
    return obj
