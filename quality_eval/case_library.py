"""原创实战候选场景；依据用户五类目标和既有模块，不冒充真实拍摄/专家评测。"""
from pathlib import Path
import json
from agent_core import Asset

ROOT = Path(__file__).resolve().parent


def create_library():
    dialogue = [
        '雨夜的值班室。老周坐在桌左，小唐在桌右，阿禾站在靠门一侧。老周把值班表压平。老周：昨晚十点，谁在接线？小唐：我。阿禾没有抬头，手里的旧接头停在半圈的位置。老周：记录为什么空了七分钟？小唐先看墙上的钟，再把眼睛收回来。小唐：我以为那一班已经交了。',
        '老周没有立刻接话。小唐：我问过阿禾，他说机器好了。阿禾抬眼，却先看向小唐的手。阿禾：我说的是灯亮了。小唐：那不就是能用？阿禾把接头轻轻放在桌边。阿禾：灯亮和有人听见，是两件事。老周仍压着值班表。',
        '小唐：我不是想推给谁。阿禾：我也没这么说。小唐伸手要拿值班表，老周没有松开。小唐把手停在纸上方。老周：先别急着解释。我只问那七分钟，你听到了什么？门外雨水从伞尖滴下来，阿禾让开一只脚。',
        '小唐：有敲击声。我以为是线路杂音。阿禾这次先抬头，老周晚一点才把手从纸上移开。老周：几下？小唐：三下，停一下，又三下。阿禾看向桌上的旧接头。阿禾：那是我们的回呼。小唐嘴唇张开，没能立刻说出话。',
        '小唐：我不知道。我那时候还没学到。老周：你知道可以喊人。小唐：你说过，能自己处理的别喊。老周的拇指沿纸边停住。阿禾捡起接头，却没有继续拧。老周：那句话，是让你判断，不是让你硬撑。小唐：可我不知道哪一刻该算硬撑。',
        '阿禾：十点零三，我也听见了。小唐看过去，老周仍看着空白的记录格。阿禾：我在门口，听了一会儿，觉得你会接。小唐：你为什么不叫我？阿禾：我怕又被你说，刚值第一班就不信你。阿禾把接头转回来，终于没再避开小唐的眼睛。',
        '老周缓缓把值班表推到桌子中间。老周：这七分钟，别只写一个名字。小唐没有去拿笔。小唐：写三个，就会变成谁也不用负责吗？老周看着他，短暂停住。老周：不会。写三个，是每个人都得把自己的那一分钟说明白。阿禾把笔转向小唐，自己仍按着笔的另一端。',
        '小唐：先从我听见的三下写。阿禾松开笔。老周把自己的椅子挪近一点，给门边的阿禾留出位置。老周：然后写，我什么时候把一句话说错了。小唐落笔，写到七分钟前又停住。阿禾把接头放在纸边，这一次没有替他接话。三个人等笔尖重新动起来。'
    ]
    comedy = ['咖啡馆打烊。阿豆是圆身浣熊店员，小芽是瘦长兔子店员。小芽站在柜台右端核对账本。阿豆在左端想展示自己能安静收杯，他先用眼神量好一叠茶杯，抬起手，屏住呼吸。阿豆：听，没声音。最上面的杯子轻碰一声，阿豆的笑停在半边脸上。他用下巴接住滑下的杯，小芽先抬耳朵，晚一点才转眼。阿豆保持胜利的笑，膝盖却越弯越低。小芽把托盘推到他下面。阿豆终于放下杯子，轻轻吐气，托盘上那把小勺落下一声。他和小芽都不立刻说话，小芽只把账本向自己胸前收了一点。']
    emotion = ['清晨的修表铺。父亲站在工作台左边，女儿阿宁站在门右边，行李箱靠她右腿。阿宁把旧钥匙放在台上。阿宁：你别送了。父亲伸出的手停在钥匙前，转而按住一块擦表布。父亲：我本来也没打算送。阿宁看着他的外套——他已经穿好了。她没有揭穿，只把钥匙推回他够得着的位置。父亲先看钥匙，再看她的鞋，始终没抬到她脸上。阿宁：那……你进去吧。父亲把擦表布折了一次，又折了一次。阿宁的嘴角想笑，没撑住。父亲终于抬眼，点一下头，却没有走。两人都等对方先转身。']
    danger = ['峡谷吊桥。阿岚在桥头左侧，船工阿启在她右后方；远端的石背龟正抬起前爪，想跨过峡谷，尚未注意桥上的人。吊桥绳索先绷紧，阿岚的眼睛沿绳索向上找，头部随后抬起；阿启还在看脚下。巨爪遮住天空，阿岚的呼吸卡住。阿岚：退回去！石背龟前爪压低桥端，阿岚抓住阿启左袖向左后方石台退，阿启晚半拍才把重心拉回来。桥板在他们面前折裂，碎木落入峡谷。阿岚跨上石台后仍向后冲了一小步，阿启用另一只手撑住岩面。石背龟才觉察绳索震动，停住下一步。两人喘息，目光没有立刻离开巨爪。']
    quiet = ['傍晚的厨房。阿遥坐在桌右边，林叔站在左侧靠门处，桌子正中有一把空椅子。阿遥摆了三只杯子，第三只停在空椅子前。林叔看见，却没有指出来。林叔：水还热吗？阿遥摸一下第三只杯子的边沿，手没立刻收回。阿遥：还热。林叔拉开靠门的椅子，只拉到一半，等她抬眼。阿遥没有抬眼，把第三只杯子转了小半圈，杯柄仍朝空椅子。林叔把椅子轻轻推回去，站着陪她等。窗外有一辆车经过，灯影越过桌面，两人谁也没去看。']
    specs=[
      ('dialogue','夜班交接','多角色长对话文戏',dialogue,[26,28,24,27,25,22,26,18],30,['老周','小唐','阿禾'],'值班室',['值班表','旧接头','笔'],['权力询问建立防御','同一句话的理解差异','阻止抢答，逼近真实记忆','回呼信息揭示','上下级潜台词反转','第三人承认自己的沉默','从归罪转为共同承担','留下具体行动而不强行释怀'],[['克制','戒备'],['戒备','互相防御'],['防御','受压'],['受压','被击中'],['被击中','关系失衡'],['失衡','迟疑坦白'],['迟疑','共同承担'],['承担','未完全释怀']], '检验三人长期倾听、抢话前欲言又止、权力关系及跨 8 段接戏；不在 S01 预拍后续段。'),
      ('comedy','杯子别响','Pixar/DreamWorks 式轻喜剧表演',comedy,[14],15,['阿豆','小芽'],'咖啡馆',['茶杯','托盘','小勺','账本'],['自信展示经小失误变为体面崩塌'],[['装镇定','尴尬收住']], '一个完整 setup → hold → payoff → reaction；夸张来自阿豆的面子，不把所有人做成同步惊讶。'),
      ('emotion','钥匙放这里','强情绪人物戏',emotion,[27],30,['父亲','阿宁'],'修表铺',['旧钥匙','擦表布','行李箱'],['父女用逞强掩盖舍不得'],[['逞强','无法转身']], '真实情绪强度高，动作幅度可以小；不能用泪光标签、大运镜或反复切近景代替过程。'),
      ('danger','吊桥上的影子','巨物/动作/危险场面',danger,[18],30,['阿岚','阿启','石背龟'],'峡谷吊桥',['桥绳','桥板'],['从发现威胁到身体避险与惯性恢复'],[['发现','惊险稳住']], '危险链完整；主观机位由攻击空间和受害者信息限制触发，越轴及错误左右关系必须拦截。'),
      ('quiet','空出来的椅子','安静、克制、停顿和潜台词',quiet,[24],30,['阿遥','林叔'],'厨房',['杯子','空椅子'],['不说破第三只杯子，允许两个人共处沉默'],[['回避','被安静接纳']], '一个成立的安静长镜头可高质量；不要求 POV、荷兰角、极端机位或不停动作。')]
    for case_id,title,category,chunks,durations,profile,characters,scene,props,goals,emotions,focus in specs:
        directory=ROOT/'cases'/case_id;directory.mkdir(parents=True,exist_ok=True)
        script='\n\n'.join(chunks)+'\n'
        (directory/'script.txt').write_text(script,encoding='utf-8')
        assets=[Asset(name,'creature' if name=='石背龟' else 'character').to_dict() for name in characters]
        assets += [Asset(scene,'scene').to_dict(),Asset('Blocking','blocking',critical=False).to_dict(),Asset('style','style',critical=False).to_dict()]
        assets += [Asset(name,'prop').to_dict() for name in props]
        beats=[]
        for i,(chunk,duration,goal,emotion) in enumerate(zip(chunks,durations,goals,emotions),1):
            beats.append({'segment_id':f'S{i:02}','estimated_duration_sec':duration,'dramatic_goal':goal,'emotion_curve':emotion,'start_content':chunk,'end_content':chunk,'required_assets':[a['asset_id'] for a in assets],'complexity_notes':focus if i==1 else '只保留情绪/关系 Beat 描述；进入当前段后再进行负荷复核和详细导演设计。'})
        data={'case_id':case_id,'title':title,'category':category,'origin':'本轮原创实战候选，不是用户既有事实、真实拍摄记录或专家通过案例','profile':profile,'characters':characters,'focus':focus,'assumptions':['图像资产待用户明确决定；不虚构看图结果','时长是导演初步估计，需要对白试读/表演试演核实','是否接近传统动画须人工评审，不能由结构合规直接下结论'],'method_sources':['AGENT.md','modules/01_SCRIPT_ANALYSIS.md','modules/03_SEGMENTATION.md','modules/04_PERFORMANCE_DIRECTING.md','modules/05_CAMERA_DIRECTING.md','modules/06_CONTINUITY_BLOCKING.md','modules/07_HUMAN_FEEL_RULES.md'],'scene':scene,'beat_count':len(beats),'estimated_total_sec':sum(durations)}
        understanding={'summary':goals[0],'story_goal_and_conflict':[goals[0],focus],'relationships_and_subtext':{'dialogue':['老周有制度权力，却受自己说过的话牵制。','小唐想证明胜任，抢解释掩盖没接回呼的羞耻。','阿禾先藏在技术细节后，后承认自己的沉默也是选择。'],'comedy':['阿豆想表现能干，笑与膝盖弯下暴露相反信息。','小芽不拆台，用推托盘接住阿豆的体面。'],'emotion':['父女都说不用送，外套和折布暴露不愿分别。'],'danger':['阿岚先接收危险并拉人；阿启先注意脚下，晚半拍回到威胁。','石背龟并非恶意，只在绳索震动后觉察有人。'],'quiet':['阿遥保留空椅子的仪式，林叔选择不揭穿、不强迫她抬眼。']}[case_id],'emotion_curve':[' → '.join(e) for e in emotions],'beats':goals,'camera_opportunities':{'dialogue':['先共同空间观察，再由谁承担信息/羞耻决定视点；不机械跟随说话者。'],'comedy':['保持全身轮廓看膝盖与下巴的错位，不用切镜藏笑点。'],'emotion':['停在没说话的人，等眼神才转移信息；不预先宣布揭穿。'],'danger':['仰视压迫 → 阿岚 POV 沿巨爪路径 → 身体失衡时短暂倾斜 → 回到空间。'],'quiet':['保留空椅子负空间和杯柄信息，客观有限观察可完全成立。']}[case_id],'continuity_risks':[f'{scene}背景锚点、人物左右、轴线、道具所在手不能漂移。','后续段只接已完成段结束快照；不得继承未发生的走位。']}
        for name,value in [('case',data),('assets',{'assets':assets}),('beats',beats),('understanding',understanding)]:
            (directory/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    create_library()
