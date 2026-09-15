"""用独立 CLI 进程检验合成流程；所有项目在临时目录中，自动清理。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent


def run(python, example):
    with tempfile.TemporaryDirectory(prefix='animation-director-smoke-') as directory:
        def cli(*args, expected=0):
            result = subprocess.run([python, '-m', 'agent_core', '--store', str(Path(directory) / 'projects'), *args], cwd=directory, capture_output=True, text=True)
            if result.returncode != expected:
                raise AssertionError(f'{args} 返回 {result.returncode}，期望 {expected}：{result.stderr}\n{result.stdout}')
            return result.stdout
        cli('new', 'smoke', '--profile', '15')
        for command, file in [('script','script.txt'),('understanding','understanding.json'),('assets','assets.json')]:
            cli(command, 'smoke', str(example / file))
        for asset in ['hero','dock']:
            cli('missing','smoke',asset,'--text','确认没有','--constraint','合成测试：按剧本功能、位置、尺度、商业动画风格生成。')
        cli('close-assets','smoke'); cli('finish-review','smoke'); cli('segments','smoke',str(example/'segments.json')); cli('check-assets','smoke')
        cli('submit-plan','smoke',str(example/'director_plan_S01.json')); cli('qc','smoke'); cli('plan','smoke')
        cli('generate','smoke',expected=2)
        cli('approve','smoke','--text','不可以','--revision','1',expected=2)
        cli('approve','smoke','--text','确认','--revision','1')
        output = cli('generate','smoke')
        assert 'BGM=FORBIDDEN' in output
        assert '禁止配乐' in output and '禁止背景音乐' in output
        cli('next','smoke')
        assert json.loads(cli('status','smoke'))['state'] == 'PROJECT_COMPLETE'
        print('独立进程 CLI 完整流程通过；确认前拒绝生成，合成确认后输出含 BGM 硬禁止。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--example', type=Path, default=ROOT / 'examples/engineering_workflow')
    args = parser.parse_args()
    run(args.python, args.example.resolve())
