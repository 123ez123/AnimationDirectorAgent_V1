"""在源码目录之外创建全新环境，安装 wheel 并跑独立进程完整工作流。"""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent


def main():
    wheels = sorted((ROOT / 'dist').glob('animation_director_agent-*.whl'))
    if not wheels:
        raise ValueError('请先运行 python -m pip wheel . --no-deps --wheel-dir dist')
    with tempfile.TemporaryDirectory(prefix='animation-director-wheel-check-') as directory:
        env = Path(directory) / 'venv'
        subprocess.run([sys.executable, '-m', 'venv', str(env)], check=True)
        python = str(env / 'bin/python')
        result = subprocess.run([python, '-m', 'pip', 'install', str(wheels[-1])], cwd=directory, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        result = subprocess.run([python, '-c', 'from agent_core.resources import ROOT; print(ROOT)'], cwd=directory, capture_output=True, text=True, check=True)
        print('安装后规范目录：' + result.stdout.strip())
        assert 'site-packages/agent_core/resources' in result.stdout
        subprocess.run([python, '-m', 'agent_core', 'rules'], cwd=directory, stdout=subprocess.DEVNULL, check=True)
        subprocess.run([sys.executable, str(ROOT / 'tools/smoke_test.py'), '--python', python], cwd=directory, check=True)
        print('全新环境 wheel 安装验证通过，临时项目和环境已自动清理。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
