"""一次执行一个阶段；确认须由独立命令携带用户原话和方案版本。"""
import argparse
import json
from pathlib import Path
import sys
from .project_store import ProjectStore
from .resources import ROOT
from .runtime import DirectorRuntime


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def parser():
    cli = argparse.ArgumentParser(description='动画导演 Agent：status 显示当前唯一主要动作；完整规则见 rules。')
    cli.add_argument('--store', default='projects', help='项目持久化目录，默认 projects')
    commands = cli.add_subparsers(dest='command', required=True)
    new = commands.add_parser('new', help='新建项目')
    new.add_argument('project_id')
    new.add_argument('--profile', type=int, default=None)
    new.add_argument('--config', help='仅允许更改时长 profile 的配置 JSON')
    commands.add_parser('qc-rules', help='完整 QC 清单及来源')
    commands.add_parser('rules', help='读取完整导演规则及全部模块')
    for name in ['status', 'asset-info', 'close-assets', 'finish-review', 'check-assets', 'qc', 'plan', 'generate', 'prompt', 'next']:
        sub = commands.add_parser(name)
        sub.add_argument('project_id')
    for name in ['script', 'understanding', 'assets', 'segments', 'spatial-truth']:
        sub = commands.add_parser(name)
        sub.add_argument('project_id')
        sub.add_argument('file', help='UTF-8 文本或 JSON 文件')
    image = commands.add_parser('image')
    image.add_argument('project_id')
    image.add_argument('asset_id')
    image.add_argument('paths', nargs='+', help='一个资产的全部图片绝对路径')
    missing = commands.add_parser('missing')
    missing.add_argument('project_id')
    missing.add_argument('asset_id')
    missing.add_argument('--text', required=True, help='用户原话：没有 / 确认没有 / 让模型生成')
    missing.add_argument('--constraint', action='append', required=True, help='剧情功能、位置、尺度、风格，可多次传入')
    review = commands.add_parser('review')
    review.add_argument('project_id')
    review.add_argument('asset_id')
    review.add_argument('file')
    draft = commands.add_parser('submit-plan')
    draft.add_argument('project_id')
    draft.add_argument('file')
    draft.add_argument('--reason', help='导演自我修正原因，不冒充用户修改要求')
    draft.add_argument('--change', help='修改方案时的用户要求；旧确认会清除')
    reopen = commands.add_parser('reopen-assets', help='二级操作：更新素材前清除旧方案确认并重新检查资产')
    reopen.add_argument('project_id')
    reopen.add_argument('--reason', required=True)
    reopen.add_argument('--add', help='可选：漏发的新资产清单，仅允许 UNKNOWN / OPTIONAL')
    approve = commands.add_parser('approve')
    approve.add_argument('project_id')
    approve.add_argument('--text', required=True, help='用户明确确认原话')
    approve.add_argument('--revision', type=int, required=True, help='用户看到并确认的方案版本号')
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == 'rules':
            for path in [ROOT / 'AGENT.md', *sorted((ROOT / 'modules').glob('*.md'))]:
                print(path.read_text(encoding='utf-8'))
            return 0
        if args.command == 'qc-rules':
            from .qc import rules
            print(json.dumps({'rules': rules()}, ensure_ascii=False, indent=2))
            return 0
        store = ProjectStore(args.store)
        if args.command == 'new':
            runtime = DirectorRuntime.create(store, args.project_id, args.profile, read_json(args.config) if args.config else None)
        else:
            runtime = DirectorRuntime(store, args.project_id)
            command = args.command
            if command == 'asset-info':
                print(json.dumps(store.load(args.project_id)['assets'], ensure_ascii=False, indent=2))
                return 0
            if command == 'script':
                runtime.load_script(Path(args.file).read_text(encoding='utf-8'))
            elif command in {'understanding', 'assets', 'segments', 'spatial-truth'}:
                method = {'understanding': runtime.record_understanding, 'assets': runtime.request_assets, 'segments': runtime.map_segments, 'spatial-truth': runtime.set_spatial_truth}[command]
                method(read_json(args.file))
            elif command == 'image':
                runtime.register_image(args.asset_id, args.paths)
            elif command == 'missing':
                runtime.confirm_missing(args.asset_id, args.text, args.constraint)
            elif command == 'review':
                runtime.review_image(args.asset_id, read_json(args.file))
            elif command == 'submit-plan':
                runtime.submit_plan(read_json(args.file), args.change, args.reason)
            elif command == 'reopen-assets':
                runtime.reopen_segment_assets(args.reason, read_json(args.add) if args.add else None)
            elif command == 'approve':
                runtime.approve(args.text, args.revision)
            elif command == 'qc':
                report = runtime.run_qc()
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 0 if report['passed'] else 2
            elif command in {'plan', 'generate', 'prompt'}:
                print({'plan': runtime.director_plan, 'generate': runtime.generate_prompt, 'prompt': runtime.final_prompt}[command]())
                return 0
            elif command != 'status':
                method = {'close-assets': runtime.close_asset_decision, 'finish-review': runtime.finish_asset_review, 'check-assets': runtime.check_segment_assets, 'next': runtime.next_segment}[command]
                method()
        print(json.dumps(runtime.status(), ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f'操作未完成：{error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
