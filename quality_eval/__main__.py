"""独立评测 CLI；复用原 Runtime，不自动替用户做资产或方案决定。"""
import argparse
import json
from pathlib import Path
import sys
from .freeze import ROOT as PROJECT_ROOT,verify,rollback
from .review import make_review,render_review
from .session import EvaluationSession


def main(argv=None):
    cli=argparse.ArgumentParser(description='Phase 1.5 导演质量评测；不接 API，不设置镜头配额。')
    cli.add_argument('--runs',default=str(PROJECT_ROOT/'quality_eval/runs'))
    sub=cli.add_subparsers(dest='command',required=True)
    sub.add_parser('verify-freeze')
    restore=sub.add_parser('rollback');restore.add_argument('destination')
    sub.add_parser('cases')
    sub.add_parser('summary')
    for command in ['prepare','stage-first-plan','close-assets','status','generate','next','qc','plan']:
        c=sub.add_parser(command);c.add_argument('case_id')
    missing=sub.add_parser('missing');missing.add_argument('case_id');missing.add_argument('asset_ids',nargs='+');missing.add_argument('--text',required=True);missing.add_argument('--source',required=True)
    approve=sub.add_parser('approve');approve.add_argument('case_id');approve.add_argument('--text',required=True);approve.add_argument('--revision',required=True,type=int);approve.add_argument('--source',required=True)
    template=sub.add_parser('review-template');template.add_argument('case_id');template.add_argument('--stage',choices=['DIRECTOR_PLAN','ANIMATIC','GENERATED_VIDEO'],default='DIRECTOR_PLAN');template.add_argument('--artifact');template.add_argument('--output',required=True)
    review=sub.add_parser('save-review');review.add_argument('file')
    submit=sub.add_parser('submit-plan');submit.add_argument('case_id');submit.add_argument('file');submit.add_argument('--change');submit.add_argument('--reason')
    issue=sub.add_parser('issue');issue.add_argument('case_id');issue.add_argument('--criteria',nargs='+',required=True);issue.add_argument('--feedback',required=True);issue.add_argument('--actor',required=True);issue.add_argument('--source',required=True)
    change=sub.add_parser('failure-change');change.add_argument('failure_id');change.add_argument('--text',required=True);change.add_argument('--actor',required=True);change.add_argument('--general-rule',choices=['YES','NO','UNDECIDED'],default='UNDECIDED')
    attach=sub.add_parser('failure-attach');attach.add_argument('failure_id');attach.add_argument('case_id');attach.add_argument('--actor',required=True)
    fork=sub.add_parser('revision-run');fork.add_argument('failure_id');fork.add_argument('case_id');fork.add_argument('plan_file');fork.add_argument('--actor',required=True)
    sub.add_parser('failures')
    candidate=sub.add_parser('propose-rule');candidate.add_argument('file');candidate.add_argument('--actor',required=True)
    validation=sub.add_parser('validate-rule');validation.add_argument('candidate_id');validation.add_argument('--reviews',nargs='+',required=True);validation.add_argument('--actor',required=True);validation.add_argument('--counterexamples',required=True)
    args=cli.parse_args(argv)
    try:
        if args.command=='verify-freeze':
            manifest=verify(working_root=PROJECT_ROOT);print(json.dumps({'label':manifest['label'],'files_verified':len(manifest['files']),'sha256':manifest['frozen_archive_sha256']},ensure_ascii=False));return 0
        if args.command=='rollback':print(rollback(args.destination));return 0
        session=EvaluationSession(args.runs);command=args.command
        if command=='summary':
            from .reporting import refresh
            result=refresh(session)
        elif command=='cases':
            result=[session.case(p.name) for p in sorted(session.cases_root.iterdir()) if p.is_dir()]
        elif command=='prepare':result=session.prepare(args.case_id)
        elif command=='missing':result=session.decide_missing(args.case_id,args.asset_ids,args.text,args.source)
        elif command=='close-assets':result={'pending':session.after_asset_decisions(args.case_id)}
        elif command=='stage-first-plan':result=session.stage_first_plan(args.case_id)
        elif command=='status':result=session.ledger(args.case_id)
        elif command=='approve':result=session.approve_current(args.case_id,args.text,args.revision,args.source)
        elif command=='generate':print(session.generate_current(args.case_id));return 0
        elif command=='next':session.runtime(args.case_id).next_segment();result=session.ledger(args.case_id)
        elif command=='qc':result=session.qc(args.case_id)
        elif command=='plan':print(session.runtime(args.case_id).director_plan());return 0
        elif command=='submit-plan':session.submit_plan(args.case_id,json.loads(Path(args.file).read_text(encoding='utf-8')),args.change,args.reason);result=session.ledger(args.case_id)
        elif command=='review-template':
            doc=session.store.load('eval_'+args.case_id);review=make_review(doc,args.case_id,args.stage,args.artifact)
            from .storage import atomic_write
            target=Path(args.output)
            if target.exists():raise ValueError('评测模板目标已存在，不能覆盖')
            atomic_write(target,review);target.with_suffix('.md').write_text(render_review(review),encoding='utf-8');result={'template':str(target)}
        elif command=='save-review':result=session.save_human_review(json.loads(Path(args.file).read_text(encoding='utf-8')))
        elif command=='issue':result={'failure_id':session.corpus.report(session.store.load('eval_'+args.case_id),args.case_id,args.criteria,args.feedback,args.actor,feedback_ref=args.source)}
        elif command=='failure-change':result=session.corpus.manual_change(args.failure_id,args.text,args.actor,needs_general_rule=args.general_rule)
        elif command=='failure-attach':result=session.corpus.attach_revision(args.failure_id,session.store.load('eval_'+args.case_id),args.actor)
        elif command=='revision-run':
            from .revision import fork_revision
            result=fork_revision(session,args.failure_id,session.store.load('eval_'+args.case_id),json.loads(Path(args.plan_file).read_text(encoding='utf-8')),args.actor)
        elif command=='failures':result=session.corpus.list_real()
        elif command=='validate-rule':
            from .rule_iteration import record_validation
            result={'validation_round':str(record_validation(session,args.candidate_id,args.reviews,args.actor,args.counterexamples))}
        elif command=='propose-rule':result={'proposal':str(session.corpus.propose_rule(json.loads(Path(args.file).read_text(encoding='utf-8')),args.actor))}
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except (ValueError,OSError,KeyError,TypeError) as error:
        print('评测操作未完成：'+str(error),file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
