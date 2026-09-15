"""构建安装包时复制完整规范；检查模式防止随包规则与源码规则不同。"""
import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ['modules', 'schemas', 'config', 'prompts']
FILES = ['AGENT.md', 'CODEX_HANDOFF.md']


def bundle(check=False):
    target = ROOT / 'agent_core/resources'
    source_files = [ROOT / name for name in FILES]
    for folder in FOLDERS:
        source_files.extend(sorted((ROOT / folder).glob('*')))
    if check:
        expected = {p.relative_to(ROOT) for p in source_files}
        actual = {p.relative_to(target) for p in target.rglob('*') if p.is_file()}
        if expected != actual or any(p.read_bytes() != (target / p.relative_to(ROOT)).read_bytes() for p in source_files):
            raise ValueError('安装包规范与源码不同，请重新打包')
    else:
        if target.exists():
            shutil.rmtree(target)
        for path in source_files:
            dest = target / path.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    bundle(parser.parse_args().check)
