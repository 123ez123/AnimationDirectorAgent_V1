"""文本实验室CLI；没有平台UI、视频API或生产方案自动确认入口。"""
import argparse
import json
from pathlib import Path
import sys
from .common import ROOT,read
from .executor import IsolatedExecutor
from .loop import DirectorLab

def main(argv=None):
    p=argparse.ArgumentParser(description='独立动画导演质量闭环；自动通过仍需10例人工盲审')
    p.add_argument('--workspace',default=str(ROOT/'workspaces/local'))
    p.add_argument('--backend',choices=['codex','command'],default='codex')
    p.add_argument('--command-json',help='外部文本模型执行器参数数组，必须以绝对可执行路径开头')
    p.add_argument('--model',help='仅在你明确指定模型时覆盖；默认沿用执行器默认模型')
    sub=p.add_subparsers(dest='action',required=True)
    for name in ['init','status','run-round','optimize','start-human-review']:sub.add_parser(name)
    loop=sub.add_parser('run-loop');loop.add_argument('--max-rounds',type=int)
    human=sub.add_parser('submit-human-review');human.add_argument('file')
    a=p.parse_args(argv)
    try:
        cmd=json.loads(a.command_json) if a.command_json else None
        if cmd is not None and not isinstance(cmd,list):raise ValueError('command-json必须是参数数组')
        executor=IsolatedExecutor(a.backend,cmd,a.model,timeout_sec=read(ROOT/'execution_config.json')['stage_timeouts_sec']['SCRIPT_ANALYSIS'],audit_dir=Path(a.workspace)/'calls')
        lab=DirectorLab(a.workspace,executor)
        if a.action=='init':result=lab.initialize()
        elif a.action=='status':result=lab.status()
        elif a.action=='run-round':result=lab.run_round()
        elif a.action=='run-loop':result=lab.run_loop(a.max_rounds)
        elif a.action=='optimize':result=lab.optimize_once()
        elif a.action=='start-human-review':result=lab.start_human_review()
        else:result=lab.save_human_review(read(a.file))
        print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False));return 0
    except Exception as e:
        print('实验室操作未完成：'+str(e),file=sys.stderr);return 2

if __name__=='__main__':raise SystemExit(main())
