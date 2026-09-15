"""不覆盖原导演：候选模块副本+原子活动指针，拒绝则清除候选活动资格。"""
from pathlib import Path
import os
import re
import shutil
from uuid import uuid4
from quality_eval.freeze import verify,rollback
from .common import ROOT,PROJECT,read,write,digest,ident,lock,stamp,validate
from .datasets import frozen_cases

SOURCE_PREFIXES=('agent_core/','schemas/','modules/','config/','prompts/','tests/')
SOURCE_TOP=('AGENT.md','CODEX_HANDOFF.md','pyproject.toml')

def file_manifest(folder):
    return {p.relative_to(folder).as_posix():digest(p.read_bytes()) for p in sorted(folder.rglob('*')) if p.is_file() and (p.relative_to(folder).as_posix().startswith(SOURCE_PREFIXES) or p.relative_to(folder).as_posix() in SOURCE_TOP) and '__pycache__' not in p.parts}

class Versions:
    def __init__(self,root):self.root=Path(root).resolve();self.state_path=self.root/'state.json'
    def initialize(self):
        if self.state_path.exists():raise ValueError('实验室已初始化，不覆盖历史')
        verify(working_root=PROJECT);cases=frozen_cases()
        self.root.mkdir(parents=True,exist_ok=True)
        snapshot=rollback(self.root/'versions'/'v1_0_engineered')
        manifest=file_manifest(snapshot)
        # 原冻结包只读；试验版本始终在独立副本中创建。
        state={'format_version':1,'active':'v1_0_engineered','baseline':'v1_0_engineered','frozen_dataset_hash':digest((ROOT/'datasets/frozen/manifest.json').read_bytes()),'config_hash':digest((ROOT/'config.json').read_bytes()),'versions':{'v1_0_engineered':{'path':str(snapshot),'manifest':manifest,'content_hash':digest(manifest),'parent':None,'status':'ACTIVE_BASELINE'}},'rounds':[],'release_stage':'EXPERIMENT','human_cohort':None,'events':[]}
        write(self.state_path,state,exclusive=True);return state
    def state(self):
        state=read(self.state_path)
        frozen_cases(state['frozen_dataset_hash'])
        if digest((ROOT/'config.json').read_bytes())!=state['config_hash']:raise ValueError('配置变更需新实验室，不可静默改门槛')
        return state
    def save(self,state):write(self.state_path,state)
    def snapshot(self,version=None):
        state=self.state();v=state['versions'][version or state['active']];p=Path(v['path'])
        if file_manifest(p)!=v['manifest']:raise ValueError('版本内容被静默修改')
        return p
    def propose(self,patch,eligible_clusters,config):
        validate('patch',patch);state=self.state();parent=state['active'];src=self.snapshot(parent)
        chosen={c['cluster_id']:c for c in eligible_clusters if c['eligible_for_rule']}
        if not patch['cluster_ids'] or len(set(patch['cluster_ids']))!=len(patch['cluster_ids']) or any(c not in chosen for c in patch['cluster_ids']):raise ValueError('修改必须有合格共同因果聚类')
        for cid in patch['cluster_ids']:
            c=chosen[cid];r=config['patch']
            if len(set(c['case_ids']))<r['min_cases'] or len(set(c['categories']))<r['min_categories'] or any(len(set(v['judges']))<r['judge_agreement_min'] for v in c['support']):raise ValueError('聚类缺少跨例跨类别独立Judge共同依据')
        allowed={m for cid in patch['cluster_ids'] for m in chosen[cid]['modules']}
        affected={x for cid in patch['cluster_ids'] for x in chosen[cid]['case_ids']}
        if not affected<=set(patch['validation_cases']):raise ValueError('最小修改必须重跑所有支撑失败例')
        changes=patch['changes'];rules=config['patch'];mods=[c['module'] for c in changes]
        if not changes or len(set(mods))!=len(mods) or len(mods)>rules['max_modules'] or not set(mods)<=allowed:raise ValueError('修改超出相关模块/模块预算')
        if sum(len(c['old_text'])+len(c['new_text']) for c in changes)>rules['changed_characters_max']:raise ValueError('改动字符预算超限')
        net=sum(len(c['new_text'])-len(c['old_text']) for c in changes)
        if net>rules['net_growth_max']:raise ValueError('规则净增过多，应简化而非堆叠')
        for c in changes:
            p=src/c['module'];text=p.read_text()
            if digest(p.read_bytes())!=c['before_sha256'] or text.count(c['old_text'])!=1 or c['old_text']==c['new_text']:raise ValueError('补丁原文/指纹不匹配或没有实质修改')
            if re.search(r'(每段|每镜|每个镜头|所有段).{0,24}(必须|至少|固定).{0,24}(POV|Dutch|荷兰角|极端)|(POV|Dutch|荷兰角|极端).{0,18}(配额|必备)',c['new_text'],re.I):raise ValueError('拒绝镜头技巧固定配额')
        baseline=self.snapshot(state['baseline'])
        growth=sum(len((src/m).read_text())-len((baseline/m).read_text()) for m in state['versions'][parent]['manifest'] if m.startswith('modules/'))+net
        if growth>rules['total_growth_max']:raise ValueError('累计规则增长预算超限')
        vid='candidate_'+uuid4().hex[:16];dst=self.root/'versions'/vid/'AnimationDirectorAgent_V1'
        shutil.copytree(src,dst,ignore=shutil.ignore_patterns('__pycache__'))
        for p in dst.rglob('*'):
            if p.is_dir():p.chmod(0o755)
            elif p.is_file():p.chmod(0o644)
        for c in changes:
            p=dst/c['module'];p.write_text(p.read_text().replace(c['old_text'],c['new_text']),encoding='utf-8')
        manifest=file_manifest(dst)
        changed={p for p,sha in manifest.items() if sha!=state['versions'][parent]['manifest'].get(p)}
        if changed!=set(mods):raise ValueError('候选出现补丁范围以外修改')
        state['versions'][vid]={'path':str(dst),'manifest':manifest,'content_hash':digest(manifest),'parent':parent,'status':'STAGED','patch':patch,'failed_ids':sorted(affected)}
        state['events'].append({'at':stamp(),'event':'CANDIDATE_STAGED','version':vid});self.save(state);return vid
    def decide(self,vid,decision,evidence_hash):
        state=self.state();candidate=state['versions'][ident(vid)]
        if candidate['status']!='STAGED' or candidate['parent']!=state['active']:raise ValueError('候选已处理或父版已经改变')
        self.snapshot(vid);self.snapshot(state['active'])
        report_path=self.root/'regressions'/vid/'report.json'
        if not report_path.is_file() or digest(report_path.read_bytes())!=evidence_hash:raise ValueError('没有真实封存回归报告，不能决定合入')
        report=read(report_path)
        if report['version']!=vid or report['parent_version']!=candidate['parent'] or report['content_hash']!=candidate['content_hash'] or report['decision']!=decision:raise ValueError('回归报告不属于当前候选')
        from .gates import regression_gate
        from .contracts import verify_case_record,verify_batch_contract,judge_policy_hash
        for c in list(report['parent'].values())+list(report['candidate'].values()):verify_case_record(c)
        fixed=frozen_cases(state['frozen_dataset_hash'])
        if not {c['case_id'] for c in fixed}<=set(report['expected_ids']) or report['failed_ids']!=candidate['failed_ids']:raise ValueError('Frozen/失败集回归覆盖不完整')
        if decision['passed']:
            if report.get('judge_policy_hash')!=judge_policy_hash():raise ValueError('配对回归Judge合同缺失或过期')
            verify_batch_contract(report['parent'],report['judge_policy_hash'],report['executor_identity']);verify_batch_contract(report['candidate'],report['judge_policy_hash'],report['executor_identity'])
            actual=regression_gate(report['parent'],report['candidate'],report['expected_ids'],read(ROOT/'config.json'),candidate['failed_ids'])
            if not actual['passed']:raise ValueError('真实回归分数不能支持合入')
            code=decision.get('code_tests',{})
            log=self.root/'regressions'/vid/'frozen_code_regression.txt'
            if not code.get('passed') or code.get('test_count',0)<107 or not log.is_file() or digest(log.read_bytes())!=code.get('log_sha256'):raise ValueError('冻结工程测试缺真实通过证据')
            text=log.read_text();counts=re.findall(r'Ran (\d+) tests?',text)
            if not counts or int(counts[-1])!=code['test_count'] or not re.search(r'\nOK\s*$',text) or re.search(r'FAILED|ERROR:',text):raise ValueError('封存工程日志实际不是通过结果')
        # 活动指针只在全回归之后切换；失败时父版从未被覆盖，逻辑回滚原子完成。
        candidate['status']='MERGED' if decision['passed'] else 'REJECTED_ROLLED_BACK'
        candidate['regression_decision']=decision;candidate['evidence_hash']=evidence_hash
        if decision['passed']:
            state['active']=vid;state['release_stage']='EXPERIMENT';state['human_cohort']=None
        state['events'].append({'at':stamp(),'event':candidate['status'],'version':vid});self.save(state);return state
