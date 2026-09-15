"""固定输入不改；探索/对抗每轮新写；人工留出集永不送入失败学习。"""
from difflib import SequenceMatcher
from pathlib import Path
import re
from uuid import uuid4
from .common import ROOT,read,write,digest,lock,validate,ident

CATEGORIES=['多角色长对话文戏','夸张轻喜剧表演','强情绪人物戏','巨物动作危险','安静克制潜台词']

def frozen_cases(expected_manifest_hash=None):
    folder=ROOT/'datasets/frozen';manifest=read(folder/'manifest.json')
    if expected_manifest_hash is not None and digest((folder/'manifest.json').read_bytes())!=expected_manifest_hash:raise ValueError('Frozen manifest被修改')
    expected=set(manifest['files'])|{'manifest.json'}
    actual={p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()}
    if actual!=expected:raise ValueError('Frozen目录增加/删除文件')
    for rel,sha in manifest['files'].items():
        p=Path(rel)
        if p.is_absolute() or '..' in p.parts or (folder/p).is_symlink():raise ValueError('冻结引用非法')
        if digest((folder/p).read_bytes())!=sha:raise ValueError('Frozen输入指纹不符：'+rel)
    cases=read(folder/'cases.json')
    if len({x['case_id'] for x in cases})!=len(cases):raise ValueError('Frozen ID重复')
    for c in cases:
        if (folder/'scripts'/(c['case_id']+'.txt')).read_text()!=c['script']:raise ValueError('Frozen文本副本不一致')
    return cases

def normal(script):return re.sub(r'[^\w\u4e00-\u9fff]','',script).lower()

def similarity(a,b):
    a,b=normal(a),normal(b)
    if not a or not b:return 1.0
    grams=lambda x:{x[i:i+5] for i in range(max(1,len(x)-4))}
    x,y=grams(a),grams(b)
    overlap=len(x&y)/max(1,min(len(x),len(y)))
    return max(SequenceMatcher(None,a,b,autojunk=False).ratio(),overlap)

class NearDuplicateError(ValueError):
    """只有明确的去重拒绝可以重试，磁盘/合同异常不能被当成去重失败吞掉。"""

class NoveltyIndex:
    def __init__(self,path,threshold=.65):self.path=Path(path);self.threshold=threshold
    def reserve(self,case,phase,cohort_id=None):
        if phase not in {'FROZEN','EXPLORATION','ADVERSARIAL','HUMAN_GOLDEN'}:raise ValueError('测试分区非法')
        if cohort_id is not None:
            if phase!='HUMAN_GOLDEN':raise ValueError('只有人工留出集可以绑定cohort')
            ident(cohort_id)
        with lock(self.path.with_suffix('.lock')):
            rows=read(self.path) if self.path.exists() else []
            if any(similarity(case['script'],x['script'])>=self.threshold for x in rows):raise NearDuplicateError('新案例与已见输入近重复，重新写作')
            row={'case_id':case['case_id'],'phase':phase,'input_hash':digest(case['script']),'script':case['script'],'case':case}
            if cohort_id is not None:row['cohort_id']=cohort_id
            rows.append(row)
            write(self.path,rows)
    def accepted_human_cases(self,cohort_id):
        ident(cohort_id)
        with lock(self.path.with_suffix('.lock')):
            rows=read(self.path) if self.path.exists() else []
            accepted=[]
            for row in rows:
                if row.get('phase')!='HUMAN_GOLDEN' or row.get('cohort_id')!=cohort_id:continue
                case=row.get('case')
                if not case or case.get('case_id')!=row['case_id'] or case.get('script')!=row['script'] or digest(case['script'])!=row['input_hash'] or case.get('origin')!='HUMAN_GOLDEN':raise ValueError('人工留出集已接受输入记录不完整或被修改')
                accepted.append(case)
            if len({c['case_id'] for c in accepted})!=len(accepted):raise ValueError('人工留出集已接受ID重复')
            return accepted
    def seed_frozen(self,cases):
        with lock(self.path.with_suffix('.lock')):
            if self.path.exists():return
            write(self.path,[{'case_id':c['case_id'],'phase':'FROZEN','input_hash':digest(c['script']),'script':c['script']} for c in cases])
    def phases(self):return read(self.path) if self.path.exists() else []

def generate_cases(executor,index,phase,count,attempts_max=30,initial_cases=None,checkpoint=None,cohort_id=None):
    from .contracts import role_instruction,role_schema
    seeds=read(ROOT/'datasets/adversarial_seeds.json');cases=list(initial_cases or [])
    if cohort_id is not None:
        if phase!='HUMAN_GOLDEN':raise ValueError('只有人工留出集可以绑定cohort')
        accepted=index.accepted_human_cases(cohort_id)
        # reserve是首批输入的持久事实；checkpoint可能在随后中断，恢复不能换题。
        if len(cases)>len(accepted) or cases!=accepted[:len(cases)]:raise ValueError('人工留出集checkpoint不是已接受输入列表的前缀')
        if len(accepted)>count:raise ValueError('人工留出集已接受数量超过固定配额')
        if len(cases)<len(accepted):
            cases=accepted
            if checkpoint is not None:checkpoint(list(cases))
    if len(cases)>count:raise ValueError('初始案例数量超过固定配额')
    if len(cases)==count:return cases
    for attempt in range(attempts_max):
        if len(cases)==count:return cases
        category=CATEGORIES[len(cases)%len(CATEGORIES)]
        if phase=='ADVERSARIAL':category=['多角色长对话文戏','巨物动作危险','多角色长对话文戏','强情绪人物戏','安静克制潜台词'][len(cases)%len(seeds)]
        payload={'task':'原创完整剧本，不写拍摄方案','category':category,'random_seed':uuid4().hex,'profile_options':[15,30],'external_assets':'NONE_IN_THIS_SYNTHETIC_TEST_WORLD','scene_scope':'一个可完整演出的场景；多角色长对话允许多个戏剧单元，其它场景建议15–30秒的内容；不删掉需要的情绪停顿。'}
        if phase=='ADVERSARIAL':payload['scenario_constraints']=seeds[len(cases)%len(seeds)]['scenario_constraints']
        # 不传旧剧本、评分、导演模块或失败库，随机种子只是变化条件不是质量配额。
        result=executor.call('test_screenwriter',payload,role_instruction('test_screenwriter'),role_schema('test_screenwriter'))
        validate('screenplay',result)
        if result['category']!=category:raise ValueError('Screenwriter改变场景类别')
        case={**result,'case_id':phase.lower()+'_'+uuid4().hex[:16],'origin':phase,'assets_policy':'NO_EXTERNAL_ASSETS_SYNTHETIC','human_gold_status':'UNREVIEWED'}
        try:
            if cohort_id is None:index.reserve(case,phase)
            else:index.reserve(case,phase,cohort_id=cohort_id)
        except NearDuplicateError:
            if phase=='HUMAN_GOLDEN':raise
            continue
        cases.append(case)
        if checkpoint is not None:checkpoint(list(cases))
        if len(cases)==count:return cases
    raise ValueError('新案例数量/新颖度不足，本轮不能用旧案例补齐')
