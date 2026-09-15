"""源码运行读取原文件；安装包读取完整随包规范，不另写简化导演规则。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if not (ROOT / 'CODEX_HANDOFF.md').is_file():
    ROOT = Path(__file__).resolve().parent / 'resources'


def read_text(relative):
    return (ROOT / relative).read_text(encoding='utf-8')
