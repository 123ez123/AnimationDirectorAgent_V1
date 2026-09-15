"""隔离写作→冻结导演→三独立初评→失败聚类→小补丁→配对回归→人工闸门。"""
from pathlib import Path
from statistics import mean
import json
import subprocess
import sys
from uuid import uuid4
from .common import ROOT,DIMENSIONS,JUDGES,read,write,digest,ident,lock,stamp,validate
from .versions import Versions
from .datasets import frozen_cases,NoveltyIndex,generate_cases
from .contracts import role_instruction,role_schema,judge_policy_hash,verify_case_record,verify_batch_contract
from .clustering import clusters,engineer_packet
from .workflow import FrozenWorkflow,BudgetExecutor
from .gates import release_gate,regression_gate

class DirectorLab:
    def __init__(self,root,executor=None,executor_identity=None):
        self.root=Path(root).resolve();self.versions=Versions(self.root);self.executor=executor
        self.config=read(ROOT/'config.json')
        self.identity=executor_identity or digest({'kind':getattr(executor,'kind','UNCONFIGURED'),'command':getattr(executor,'command',None),'model':getattr(executor,'model',None),'binary_sha256':digest(Path(executor.executable).read_bytes()) if getattr(executor,'executable',None) and Path(executor.executable).is_file() else None})
    def initialize(self):
        s=self.versions.initialize();NoveltyIndex(self.root/'novelty.json',self.config['generation']['novelty_similarity_max']).seed_frozen(frozen_cases(s['frozen_dataset_hash']));return self.status()
    def status(self):
        s=self.versions.state();self.versions.snapshot()
        if s['release_stage']=='RELEASE_CANDIDATE' and (not self._human_pass(s) or self._streak(s)<self.config['release']['consecutive_rounds']):raise ValueError('RC证据不再满足门槛')
        return {'active_version':s['active'],'release_stage':s['release_stage'],'round_count':len(s['rounds']),'human_cohort':s['human_cohort'],'claim':'自动方案评测与人工盲审分别记录；不证明成片质量，真实项目确认门保持。'}
    def _require_executor(self):
        if self.executor is None:raise ValueError('没有配置隔离模型执行器；无真实评分')
        return BudgetExecutor(self.executor,self.config['generation']['calls_per_round_max'])
    def _eval(self,cases,version,folder,budget):
        workflow=FrozenWorkflow(self.versions.snapshot(version),folder,budget,self.config,self.identity)
        result={}
        for c in cases:
            print(json.dumps({'stage':'DIRECT_AND_INDEPENDENT_JUDGE','case_id':c['case_id'],'version':version},ensure_ascii=False),flush=True)
            result[c['case_id']]=workflow.run_case(c)
        return result
    def _round_reports(self,state):
        reports=[];seen_unknown=set()
        for item in state['rounds']:
            if 'reset_reason' in item:
                reports=[];continue
            p=self.root/'rounds'/item['round_id']/'report.json'
            if not p.is_file() or digest(p.read_bytes())!=item['report_sha256']:raise ValueError('已封存轮次被改写')
            r=read(p)
            inputs_path=p.parent/'inputs.json'
            if r['release_gate']['passed']:
                if not inputs_path.is_file() or digest(inputs_path.read_bytes())!=item.get('inputs_sha256'):raise ValueError('通过轮缺少封存输入')
                inputs=read(inputs_path);fixed=frozen_cases(state['frozen_dataset_hash'])
                current_unknown={c['case_id'] for c in inputs if c['origin']!='FROZEN_INPUT'}
                if current_unknown & seen_unknown:raise ValueError('通过轮复用了旧未知例，不能计为连续新测试')
                by_id={c['case_id']:c for c in inputs}
                if len(by_id)!=len(inputs) or set(by_id)!=set(r['expected_ids']) or set(r['cases'])!=set(by_id):raise ValueError('通过轮输入/预期/实际案例覆盖不一致')
                if any(by_id.get(c['case_id'])!=c for c in fixed):raise ValueError('通过轮没有覆盖Frozen全量原输入')
                for phase,key in [('EXPLORATION','exploration_count'),('ADVERSARIAL','adversarial_count')]:
                    unknown=[c for c in inputs if c['origin']==phase]
                    if len(unknown)!=self.config['generation'][key]:raise ValueError('通过轮缺少每轮未知探索/对抗例')
                if len(inputs)!=len(fixed)+self.config['generation']['exploration_count']+self.config['generation']['adversarial_count']:raise ValueError('通过轮样本数量不完整')
                known={x['case_id']:x for x in read(self.root/'novelty.json')}
                for cid,c in by_id.items():
                    if r['cases'][cid]['input_hash']!=digest(c):raise ValueError('轮次案例指纹不属于封存输入')
                    if c['origin']!='FROZEN_INPUT' and (cid not in known or known[cid]['phase']!=c['origin'] or known[cid]['input_hash']!=digest(c['script'])):raise ValueError('未知案例没有新颖度/分区登记')
            if inputs_path.is_file():seen_unknown.update(c['case_id'] for c in read(inputs_path) if c['origin']!='FROZEN_INPUT')
            verify_batch_contract(r['cases'],r['judge_policy_hash'],r['executor_identity'])
            for c in r['cases'].values():verify_case_record(c)
            checked=release_gate(r['cases'],r['expected_ids'],self.config)
            if r['release_gate']['passed']!=checked['passed'] or r['release_gate']['metrics']!=checked['metrics']:raise ValueError('轮次发布门与实际案例评分不一致')
            if r['content_hash']!=state['versions'][r['version']]['content_hash']:raise ValueError('轮次版本指纹不一致')
            if r['version']==state['active'] and r['judge_policy_hash']==judge_policy_hash() and r['executor_identity']==self.identity:reports.append(r)
            else:reports=[]
        return reports
    def _streak(self,state):
        n=0
        for r in reversed(self._round_reports(state)):
            if r['release_gate']['passed']:n+=1
            else:break
        return n
    def run_round(self):
        with lock(self.root/'operation.lock'):
            state=self.versions.state();budget=self._require_executor();round_policy=judge_policy_hash()
            if state['release_stage']=='RELEASE_CANDIDATE':raise ValueError('RC已建立；新试验请创建新实验室，不能静默扩展学习')
            rid='round_'+uuid4().hex[:16];folder=self.root/'rounds'/rid;folder.mkdir(parents=True)
            index=NoveltyIndex(self.root/'novelty.json',self.config['generation']['novelty_similarity_max'])
            cases=frozen_cases(state['frozen_dataset_hash'])
            try:
                for phase,key in [('EXPLORATION','exploration_count'),('ADVERSARIAL','adversarial_count')]:
                    cases+=generate_cases(budget,index,phase,self.config['generation'][key],self.config['generation']['attempts_max'])
                write(folder/'inputs.json',cases,exclusive=True)
                results=self._eval(cases,state['active'],folder/'evaluation',budget)
                verify_batch_contract(results,round_policy,self.identity)
                if judge_policy_hash()!=round_policy:raise ValueError('整轮执行中Judge合同发生变化')
                gate=release_gate(results,[c['case_id'] for c in cases],self.config)
            except Exception as error:
                results={};gate={'passed':False,'reasons':['本轮错误：'+str(error)],'metrics':None}
            aggregate=clusters(results,self.config)
            report={'round_id':rid,'version':state['active'],'content_hash':state['versions'][state['active']]['content_hash'],'judge_policy_hash':round_policy,'executor_identity':self.identity,'cases':results,'expected_ids':[c['case_id'] for c in cases],'release_gate':gate,'failure_clusters':aggregate,'calls':budget.count,'at':stamp()}
            write(folder/'report.json',report,exclusive=True)
            state['rounds'].append({'round_id':rid,'report_sha256':digest((folder/'report.json').read_bytes()),'inputs_sha256':digest((folder/'inputs.json').read_bytes()) if (folder/'inputs.json').is_file() else None});self.versions.save(state)
            # 第一次达到自动门槛就安排10例人工盲审；不等三轮后偷偷宣布完成。
            if gate['passed'] and state['human_cohort'] is None:
                state['release_stage']='HUMAN_GOLDEN_PENDING';self.versions.save(state)
                try:self._make_human_cohort(state,budget)
                except Exception as error:
                    state=self.versions.state();state['events'].append({'event':'HUMAN_COHORT_CREATION_INCOMPLETE','error':str(error),'at':stamp()});self.versions.save(state)
                state=self.versions.state()
            if not gate['passed'] and state['human_cohort'] is not None:
                state['events'].append({'event':'HUMAN_COHORT_INVALIDATED_AFTER_AUTO_FAILURE','cohort':state['human_cohort'],'at':stamp()})
                state['human_cohort']=None;state['release_stage']='EXPERIMENT';self.versions.save(state)
            self._refresh_stage()
            return {'round_id':rid,'release_gate':gate,'consecutive_passes':self._streak(self.versions.state()),'release_stage':self.versions.state()['release_stage'],'eligible_clusters':sum(c['eligible_for_rule'] for c in aggregate),'calls':budget.count}
    def optimize_once(self):
        # 本轮用户只授权执行层修复与艺术基线；基线前及当前任务期间都禁止规则学习。
        if not read(ROOT/'execution_config.json')['skill_engineer_enabled']:return {'status':'SKILL_ENGINEER_LOCKED','rule_changed':False,'reason':'当前用户禁止修改导演模块；先完成15例有效基线'}
        with lock(self.root/'operation.lock'):
            state=self.versions.state();budget=self._require_executor()
            if state['human_cohort'] is not None or state['release_stage'] in ('RELEASE_CANDIDATE','HUMAN_GOLDEN_PENDING'):raise ValueError('人工盲审期间禁止规则学习；失败后另开未见案例批次')
            reports=self._round_reports(state)
            if not reports:raise ValueError('先运行真实独立评测建立失败证据')
            # 聚合所有当前版已封存非人工失败，避免只凭最后一个案例改Skill。
            seen={cid:c for r in reports for cid,c in r['cases'].items()};items=clusters(seen,self.config)
            eligible=[c for c in items if c['eligible_for_rule']]
            if not eligible:return {'status':'INSUFFICIENT_COMMON_FAILURE_EVIDENCE','rule_changed':False}
            packet=engineer_packet(eligible,self.versions.snapshot())
            packet['patch_budget']=self.config['patch']
            patch=budget.call('skill_engineer',packet,role_instruction('skill_engineer'),role_schema('skill_engineer'))
            validate('patch',patch);vid=self.versions.propose(patch,eligible,self.config)
            return self._regress_candidate(vid,budget,seen)
    def _regress_candidate(self,vid,budget,seen):
        state=self.versions.state();regression_policy=judge_policy_hash();v=state['versions'][vid];folder=self.root/'regressions'/vid;folder.mkdir(parents=True)
        # 必须覆盖原Frozen全量+本轮已见未知集+全部失败支撑例，父/候选同输入重新独立评分。
        fixed=frozen_cases(state['frozen_dataset_hash']);cases={c['case_id']:c for c in fixed}
        latest=self._round_reports(state)[-1]['cases']
        paired_ids=set(latest)|set(v['failed_ids'])
        cases.update({cid:r['case'] for cid,r in seen.items() if cid in paired_ids and r['case']['origin']!='HUMAN_GOLDEN'})
        expected=sorted(cases);write(folder/'inputs.json',list(cases.values()),exclusive=True)
        try:
            parent=self._eval(list(cases.values()),v['parent'],folder/'parent',budget)
            candidate=self._eval(list(cases.values()),vid,folder/'candidate',budget)
            verify_batch_contract(parent,regression_policy,self.identity);verify_batch_contract(candidate,regression_policy,self.identity)
            if judge_policy_hash()!=regression_policy:raise ValueError('配对回归执行中Judge合同发生变化')
            gate=regression_gate(parent,candidate,expected,self.config,v['failed_ids'])
            tests=self._code_regression(vid,folder)
            if not tests['passed']:gate={'passed':False,'reasons':gate['reasons']+['冻结工程回归测试失败'],'code_tests':tests}
            else:gate['code_tests']=tests
        except Exception as error:
            parent={};candidate={};tests={'passed':False,'error':str(error)};gate={'passed':False,'reasons':['回归异常/预算不足：'+str(error)],'code_tests':tests}
        report={'version':vid,'parent_version':v['parent'],'content_hash':v['content_hash'],'judge_policy_hash':regression_policy,'executor_identity':self.identity,'expected_ids':expected,'frozen_ids':[c['case_id'] for c in fixed],'failed_ids':v['failed_ids'],'parent':parent,'candidate':candidate,'decision':gate,'at':stamp()}
        write(folder/'report.json',report,exclusive=True)
        self.versions.decide(vid,gate,digest((folder/'report.json').read_bytes()))
        return {'version':vid,'status':self.versions.state()['versions'][vid]['status'],'decision':gate,'active_version':self.versions.state()['active']}
    def _code_regression(self,vid,folder):
        p=subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-t','.'],cwd=self.versions.snapshot(vid),capture_output=True,text=True,timeout=60)
        text=p.stdout+p.stderr;(folder/'frozen_code_regression.txt').write_text(text)
        import re
        m=re.search(r'Ran (\d+) tests?',text)
        return {'passed':p.returncode==0 and m is not None and int(m.group(1))>=107,'test_count':int(m.group(1)) if m else 0,'log_sha256':digest(text.encode())}
    def _make_human_cohort(self,state,budget):
        # 先登记批次，再逐例checkpoint；中断只能重试这批输入，不能换走低分题。
        cohort=state['human_cohort'];golden_policy=judge_policy_hash()
        if cohort is None:
            cohort='golden_'+uuid4().hex[:16];folder=self.root/'human'/cohort;folder.mkdir(parents=True)
            write(folder/'inputs.json',[],exclusive=True)
            state.update(human_cohort=cohort,release_stage='HUMAN_GOLDEN_PENDING',human_inputs_sha256=digest((folder/'inputs.json').read_bytes()),human_version=state['active'],human_content_hash=state['versions'][state['active']]['content_hash'])
            self.versions.save(state)
        folder=self.root/'human'/cohort
        if state['release_stage']!='HUMAN_GOLDEN_PENDING' or state['human_version']!=state['active'] or state['human_content_hash']!=state['versions'][state['active']]['content_hash']:raise ValueError('不能替换已有盲审或改变候选')
        if digest((folder/'inputs.json').read_bytes())!=state['human_inputs_sha256']:raise ValueError('首批盲审输入被改写')
        initial=read(folder/'inputs.json')
        # 若在发布盲审材料前中断，清理未发布的输出；首批输入和原评估证据不删除。
        import shutil
        if (folder/'blind_packets').exists():shutil.rmtree(folder/'blind_packets')
        for name in ('sealed_automatic_results.json','sealed_manifest.json','human_review_template.json'):
            if (folder/name).exists():(folder/name).unlink()
        def checkpoint(cases):
            write(folder/'inputs.json',cases)
            state['human_inputs_sha256']=digest((folder/'inputs.json').read_bytes());self.versions.save(state)
        cases=generate_cases(budget,NoveltyIndex(self.root/'novelty.json',self.config['generation']['novelty_similarity_max']),'HUMAN_GOLDEN',self.config['human']['case_count'],self.config['generation']['attempts_max'],initial_cases=initial,checkpoint=checkpoint,cohort_id=cohort)
        checkpoint(cases)
        if len(cases)!=10 or len({c['case_id'] for c in cases})!=10 or any(c['origin']!='HUMAN_GOLDEN' for c in cases):raise ValueError('盲审必须是首批10个唯一留出输入')
        results=self._eval(cases,state['active'],folder/('sealed_automatic_'+uuid4().hex[:10]),budget)
        verify_batch_contract(results,golden_policy,self.identity)
        if judge_policy_hash()!=golden_policy:raise ValueError('留出集评审执行中Judge合同发生变化')
        gate=release_gate(results,[c['case_id'] for c in cases],self.config)
        # 不按自动分挑掉低分例：第一批随机10例全部进入匿名材料。
        # 匿名随机顺序，人工文件里不出现版本hash、自动评分、Judge评语或改动。
        import secrets
        secrets.SystemRandom().shuffle(cases);mapping={}
        for i,c in enumerate(cases,1):
            blind='H'+str(i).zfill(2);mapping[blind]=c['case_id']
            write(folder/'blind_packets'/(blind+'.json'),results[c['case_id']].get('director_packet',{'script':c['script'],'segments':[],'incomplete_director_plan':True}),exclusive=True)
        manifest={'cohort_id':cohort,'version':state['active'],'content_hash':state['versions'][state['active']]['content_hash'],'judge_policy_hash':golden_policy,'executor_identity':self.identity,'case_map':mapping,'automatic_report_hash':digest(results),'inputs_sha256':state['human_inputs_sha256'],'automatic_gate':gate,'blind_hashes':{b:digest((folder/'blind_packets'/(b+'.json')).read_bytes()) for b in mapping},'not_for_learning':True}
        write(folder/'sealed_automatic_results.json',results,exclusive=True)
        manifest['sealed_results_sha256']=digest((folder/'sealed_automatic_results.json').read_bytes())
        write(folder/'sealed_manifest.json',manifest,exclusive=True)
        state['human_manifest_sha256']=digest((folder/'sealed_manifest.json').read_bytes())
        template={'origin':'HUMAN_MANUAL','cohort_id':cohort,'reviewer':'','source_ref':'','reviews':[{'blind_id':b,'packet_sha256':manifest['blind_hashes'][b],'scores':{d:None for d in DIMENSIONS},'ai_smell':None,'decision':'PENDING','feedback':''} for b in mapping],'final_candidate_approval':'PENDING'}
        write(folder/'human_review_template.json',template,exclusive=True)
        state['human_cohort']=cohort;state['release_stage']='HUMAN_GOLDEN_REVIEW';self.versions.save(state)
    def start_human_review(self):
        with lock(self.root/'operation.lock'):
            state=self.versions.state()
            if state['human_cohort'] is not None and state['release_stage']!='HUMAN_GOLDEN_PENDING':raise ValueError('已有盲审批次，不得换掉不喜欢的题')
            if self._streak(state)<1 or state['release_stage']!='HUMAN_GOLDEN_PENDING':raise ValueError('需首次自动达标并进入人工待建状态')
            self._make_human_cohort(state,self._require_executor());return self.status()

    def save_human_review(self,review):
        with lock(self.root/'operation.lock'):
            validate('human_review',review);state=self.versions.state();cohort=ident(review['cohort_id'])
            if cohort!=state['human_cohort']:raise ValueError('人工批次已过期或不属于当前候选')
            folder=self.root/'human'/cohort
            if digest((folder/'sealed_manifest.json').read_bytes())!=state.get('human_manifest_sha256'):raise ValueError('盲审封存清单被改写')
            manifest=read(folder/'sealed_manifest.json')
            if manifest['version']!=state['active'] or manifest['content_hash']!=state['versions'][state['active']]['content_hash']:raise ValueError('候选变更，旧人工审不能复用')
            if manifest['judge_policy_hash']!=judge_policy_hash() or manifest['executor_identity']!=self.identity:raise ValueError('评审或模型合同改变，需要新盲审批次')
            entries=review['reviews'];expected=manifest['case_map']
            if len(entries)!=10 or {e['blind_id'] for e in entries}!=set(expected):raise ValueError('人工须覆盖10个唯一盲审案例')
            for e in entries:
                actual=digest((folder/'blind_packets'/(e['blind_id']+'.json')).read_bytes())
                if e['packet_sha256']!=actual or actual!=manifest['blind_hashes'][e['blind_id']]:raise ValueError('人工审的方案内容已被修改')
            if any(e['decision']=='APPROVE' and not e['feedback'].strip() for e in entries):raise ValueError('人工批准必须有实际评价说明')
            path=folder/'human_reviews'/('review_'+uuid4().hex[:16]+'.json');write(path,review,exclusive=True)
            state['latest_human_review']={'cohort':cohort,'path':str(path),'sha256':digest(path.read_bytes())};self.versions.save(state)
            if review['final_candidate_approval']=='REJECT_RC' or any(e['decision']=='REJECT' for e in entries):
                state['events'].append({'event':'HUMAN_REJECTED','cohort':cohort,'at':stamp(),'review_sha256':digest(path.read_bytes())});state['human_cohort']=None;state['release_stage']='EXPERIMENT'
                # 重置连续通过计数，下一次必须新盲审，旧题不用于学习。
                state['rounds'].append({'round_id':'human_reject_'+uuid4().hex[:16],'reset_reason':'HUMAN_REJECTION'})
                self.versions.save(state)
            else:self._refresh_stage()
            return self.status()
    def _human_pass(self,state):
        if state['human_cohort'] is None:return False
        folder=self.root/'human'/state['human_cohort']
        manifest_path=folder/'sealed_manifest.json'
        if not manifest_path.is_file() and state['release_stage']=='HUMAN_GOLDEN_PENDING':return False
        if digest(manifest_path.read_bytes())!=state.get('human_manifest_sha256'):raise ValueError('人工盲审封存清单被改写')
        manifest=read(manifest_path)
        if digest((folder/'inputs.json').read_bytes())!=manifest['inputs_sha256'] or manifest['inputs_sha256']!=state.get('human_inputs_sha256'):raise ValueError('原10个留出输入被修改')
        if manifest['content_hash']!=state['versions'][state['active']]['content_hash'] or manifest['judge_policy_hash']!=judge_policy_hash() or manifest['executor_identity']!=self.identity:return False
        result_path=folder/'sealed_automatic_results.json'
        if digest(result_path.read_bytes())!=manifest['sealed_results_sha256']:raise ValueError('人工留出集自动初评被改写')
        sealed=read(result_path)
        original=read(folder/'inputs.json');by_id={c['case_id']:c for c in original}
        if len(original)!=10 or len(by_id)!=10 or set(by_id)!=set(manifest['case_map'].values()) or set(sealed)!=set(by_id):raise ValueError('人工留出集不是原10个唯一输入')
        if any(c['origin']!='HUMAN_GOLDEN' or sealed[cid]['case']!=c for cid,c in by_id.items()):raise ValueError('人工留出输入与自动初评不一致')
        verify_batch_contract(sealed,manifest['judge_policy_hash'],manifest['executor_identity'])
        for c in sealed.values():verify_case_record(c)
        checked=release_gate(sealed,list(manifest['case_map'].values()),self.config)
        if not checked['passed']:return False
        for b,h in manifest['blind_hashes'].items():
            if digest((folder/'blind_packets'/(b+'.json')).read_bytes())!=h:raise ValueError('盲审方案被改写')
        last=state.get('latest_human_review')
        if not last or last['cohort']!=state['human_cohort']:return False
        p=Path(last['path'])
        if p.parent!=folder/'human_reviews' or digest(p.read_bytes())!=last['sha256']:raise ValueError('人工评审文件被改写')
        review=read(p);validate('human_review',review);entries=review['reviews'];t=self.config['human']
        if len({e['blind_id'] for e in entries})!=10 or {e['blind_id'] for e in entries}!=set(manifest['case_map']):return False
        if any(e['packet_sha256']!=manifest['blind_hashes'][e['blind_id']] or not e['feedback'].strip() for e in entries):return False
        if review['final_candidate_approval']!='APPROVE_RC' or sum(e['decision']=='APPROVE' for e in entries)<t['required_explicit_approvals']:return False
        if any(any(e['scores'][d] is None for d in DIMENSIONS) or e['ai_smell'] is None for e in entries):return False
        if mean(mean(e['scores'].values()) for e in entries)<t['score_min']:return False
        if any(mean(e['scores'].values())<t['case_min'] or e['ai_smell']>=t['ai_smell_case_exclusive_max'] for e in entries):return False
        return mean(e['ai_smell'] for e in entries)<=t['ai_smell_mean_max']
    def _refresh_stage(self):
        state=self.versions.state()
        if state['human_cohort'] and self._human_pass(state) and self._streak(state)>=self.config['release']['consecutive_rounds']:state['release_stage']='RELEASE_CANDIDATE'
        self.versions.save(state)
    def run_loop(self,max_rounds=None):
        # 有界执行不设置日后自动唤醒任务。首次自动达标就停止优化并交人工盲审。
        n=max_rounds if max_rounds is not None else self.config['generation']['rounds_max']
        if not isinstance(n,int) or n<1 or n>self.config['generation']['rounds_max']:raise ValueError('循环轮数超出明确预算')
        history=[]
        for _ in range(n):
            r=self.run_round();history.append(r)
            if r['release_stage'] in ('HUMAN_GOLDEN_REVIEW','HUMAN_GOLDEN_PENDING','RELEASE_CANDIDATE'):break
            if not r['release_gate']['passed']:history.append(self.optimize_once())
        return {'steps':history,'status':self.status(),'final_release_announced':False}
