"""只演示到导演方案待确认，绝不替用户确认或生成最终 Prompt。"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent_core import ProjectStore, DirectorRuntime


def main():
    parser = argparse.ArgumentParser(description='合成工程演示，只推进到待用户确认')
    parser.add_argument('--store', default=str(ROOT / 'projects'))
    parser.add_argument('--project', default='demo')
    args = parser.parse_args()
    example = ROOT / 'examples/engineering_workflow'
    def data(name):
        return json.loads((example / (name + '.json')).read_text(encoding='utf-8'))
    r = DirectorRuntime.create(ProjectStore(args.store), args.project, 15)
    r.load_script((example / 'script.txt').read_text(encoding='utf-8'))
    r.record_understanding(data('understanding'))
    r.request_assets(data('assets'))
    # 这是公开标明的合成测试决定，只作用于新建的 demo；不读取用户项目。
    r.confirm_missing('hero', '确认没有', ['合成演示：小林，黄色雨衣；码头左侧，正常人类尺度，商业动画。'])
    r.confirm_missing('dock', '确认没有', ['合成演示：护栏在背景，木箱右后；按人类尺度设计，商业动画。'])
    r.close_asset_decision(); r.finish_asset_review(); r.map_segments(data('segments')); r.check_segment_assets()
    r.submit_plan(data('director_plan_S01'))
    report = r.run_qc()
    if not report['passed']:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    print('以下是合成工程示例，审核记录用于测试，不是实际成片质量结论。\n')
    print(r.director_plan())
    print('当前状态：WAIT_USER_APPROVAL。演示到此停止，尚未生成最终 Prompt。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
