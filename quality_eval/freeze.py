"""验证冻结版本；回滚只解压到新的空目录，保留所有现有交付。"""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent.parent
RELEASES = ROOT.parent / 'releases'


def verify(releases=RELEASES, working_root=None):
    releases = Path(releases)
    manifest = json.loads((releases / 'v1.0-engineered.manifest.json').read_text(encoding='utf-8'))
    archive_path = releases / manifest['frozen_archive']
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    if digest != manifest['frozen_archive_sha256'] or digest != manifest['original_delivery_sha256']:
        raise ValueError('冻结包指纹不匹配')
    with zipfile.ZipFile(archive_path) as archive:
        if archive.testzip() is not None or set(archive.namelist()) != {f['path'] for f in manifest['files']}:
            raise ValueError('冻结包损坏或文件清单不一致')
        for entry in manifest['files']:
            if hashlib.sha256(archive.read(entry['path'])).hexdigest() != entry['sha256']:
                raise ValueError(f"冻结内容发生变化：{entry['path']}")
            if working_root is not None:
                relative = Path(entry['path']).relative_to('AnimationDirectorAgent_V1')
                current = Path(working_root) / relative
                if not current.is_file() or hashlib.sha256(current.read_bytes()).hexdigest() != entry['sha256']:
                    raise ValueError(f'Phase 1.5 改动了既有工程文件：{relative}')
    return manifest


def rollback(destination, releases=RELEASES):
    manifest = verify(releases)
    destination = Path(destination)
    if destination.exists():
        raise ValueError('回滚目标必须尚不存在；绝不覆盖当前目录')
    with zipfile.ZipFile(Path(releases) / manifest['frozen_archive']) as archive:
        # 解压前核对全部成员，避免路径越界或归档内符号链接。
        for name in archive.namelist():
            path = Path(name)
            if path.is_absolute() or '..' in path.parts:
                raise ValueError('冻结包存在非法路径')
        destination.mkdir(parents=True)
        archive.extractall(destination)
    return destination / 'AnimationDirectorAgent_V1'
