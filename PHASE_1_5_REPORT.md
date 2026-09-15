# Phase 1.5 导演质量实战验证：机制与当前进度

冻结和评测机制已完成。**实际导演能力验证尚未完成**：五个正式候选项目已走完完整剧本、导演理解与资产清单，当前均停在 `PROJECT_ASSET_DECISION`，等待真实用户对本轮资产的明确答复。没有代填资产确认、导演方案确认、人工分数或实际视频结果。

这一区别来自用户要求的原工作流：每例必须经过真实资产决定和用户确认。第一阶段工程验收“通过”不等于本轮剧本或导演方案被确认。

## 冻结与回滚

- 标签：`v1.0-engineered`（冻结标签；原 Python 包版本仍是 1.1.0，没有篡改版本内容）。
- [冻结压缩包](/Users/ez/动画提示词agent/releases/v1.0-engineered.zip)、[完整指纹清单](/Users/ez/动画提示词agent/releases/v1.0-engineered.manifest.json)。
- 只读展开快照：`/Users/ez/动画提示词agent/releases/v1.0-engineered/AnimationDirectorAgent_V1/`。
- 92 个原交付文件逐一核对，与冻结包、只读快照和当前工程一致。**现有工程文件改动数为 0**，原交付包未覆盖。
- SHA-256：`2029ab1a49c6e3b06484ed4a477dde7f26f39d7708c965d44e41a87a9eb6fbc9`。
- `python -m quality_eval rollback '/尚不存在的新目录'` 校验后恢复完整工程；已存在的目标拒绝覆盖。回滚恢复和拒绝覆盖均有自动化验证。

## 新增结构

```text
PHASE_1_5_REPORT.md             本报告；没有修改旧报告或 README
quality_eval/
├── rubric.json                15 项质量量尺、来源、适用边界，无技巧配额
├── DIRECTOR_QUALITY_SCORECARD.md
├── CASE_CATALOG.md            五类原创剧本、验证目标、待决定资产
├── REVIEW_PROTOCOL.md         书面方案 / Animatic / 实际视频分层评测
├── schemas/                   人工表、失败事件、规则候选 Schema
├── case_library.py / cases/   完整剧本、导演理解、资产清单、Beat 草案
├── case_director.py           本轮作者首段候选；不是通用导演算法
├── analyzer.py / controls.py  自动风险与明确标为合成的退化对照
├── review.py / media.py       人工评分、有效引用、版本/媒体指纹
├── session.py / reporting.py  接原 Runtime，真实工作流台账与刷新
├── failure_corpus.py          原方案 + 人工反馈 + 修改 + 修订，追加记录
├── revision.py               已完成段独立复评；不复制旧确认
├── rule_iteration.py          通用规则候选的跨案例证据轮次，不改 Skill
├── freeze.py / __main__.py    校验、回滚和独立中文 CLI
├── runs/                     五个正式项目；实际状态为资产决定待用户
├── failure_corpus/            当前无真实人工失败条目
└── results/                  原始测试、对照校准、真实进度与文件审计
quality_tests/                 新增独立测试，不修改原 tests/
releases/                     上一级独立冻结包、清单和只读快照
```

使用方式见 [评测 README](/Users/ez/动画提示词agent/AnimationDirectorAgent_V1/quality_eval/README.md)。所有新增内容与核心运行层隔离，没有改 `AGENT.md`、11 个模块、配置、Schema、模板、原代码或原测试。

## 五类案例

这些是依据用户目标与原模块创作的实战候选，**不是用户既有事实、真实拍摄记录或专家通过案例**。时长是初步导演估计，尚无真人试读/试演实测。

| 案例 | 类型 | Beat 与预计时长 | 主要验证点 |
|---|---|---|---|
| 夜班交接 | 三人长对话文戏 | 8 段，共 196 秒；30s profile | 谁拥有询问权、谁急着解释、谁藏在技术细节后；长期倾听、反应差、跨段接戏。只详细设计当前段，不预拍后七段。 |
| 杯子别响 | Pixar/DreamWorks 式轻喜剧 | 1 段，14 秒；15s profile | 浣熊店员的胜利笑与越弯越低的膝盖形成潜台词；杯沿与末尾小勺声完成 setup/hold/payoff/reaction。 |
| 钥匙放这里 | 强情绪人物戏 | 1 段，27 秒；30s profile | 父女逞强与已穿外套、折布、没完成的笑相矛盾；不能用标签、泪光和大运镜代替过程。 |
| 吊桥上的影子 | 巨物、动作与危险 | 1 段，18 秒；30s profile | 危险接收、真实眼位 POV、完整拉人退台、重心过冲/恢复；短暂倾斜只对应桥沉的身体失衡。 |
| 空出来的椅子 | 安静、克制与潜台词 | 1 段，24 秒；30s profile | 第三杯、半程拉椅、不抬眼与陪伴；允许单个长镜头，无 POV/荷兰角/极端机位。 |

完整剧本及资产清单见 [案例目录](/Users/ez/动画提示词agent/AnimationDirectorAgent_V1/quality_eval/CASE_CATALOG.md)。目前五例没有正式生成最终 Prompt，长文戏也没有任何后续段确认。

## 自动 QC 与首次校准结果

沿用原 QC 检查状态门禁、BGM 常量、声音通道、时长上限、镜头连续时间轴、非空字段、文字连续性快照/变更与资产决定。新增层观察动作阶段词语、表情原文、非说话角色反应、反应延迟、主观立场、POV 描述、构图重复和镜头时长分布。

**自动层只报风险，不打导演艺术分，不自动补镜头。**例如反应延迟相同，仍要判断是否共享刺激；三镜平均可能是问题，也可能有明确节奏理由；一个平视安静长镜头可以成立。

本次用临时合成退化对照实际运行发现以下盲区：

| 故意退化 | 原核心 QC | 新增层 |
|---|---|---|
| 多人反应统一为 0、听者等轮到说话才动 | 仍通过 | Q04 同步风险，必须人工判断自然性 |
| 表情仅写“惊讶” | 仍通过 | Q02 标签风险 |
| 连续平视居中中景，时长完全平均 | 仍通过 | Q10 模板机位、Q13 平均节奏风险 |
| 荷兰角动机写“为了丰富镜头” | 拒绝 | 原动机硬校验拦截 |
| 结束状态凭空交换站位 | 拒绝 | 原连续性回放拦截 |

依据：[对照校准原始记录](/Users/ez/动画提示词agent/AnimationDirectorAgent_V1/quality_eval/results/control_calibration.json)。前三项仍能过原 QC，是这轮值得重视的证据：原 QC 检查通过不能等于导演质量成立。为遵守“不改核心规范”，本轮用独立质量层揭示风险并要求人工评测，未擅自重写原规则。

## 必须人工判断的项目

[质量评测表](/Users/ez/动画提示词agent/AnimationDirectorAgent_V1/quality_eval/DIRECTOR_QUALITY_SCORECARD.md) 包含全部 15 项：动作阶段与惯性、表情过程、听者表演、多人反应差、潜台词、台词动作机械绑定、相机情绪立场、真实 POV、非常规机位动机、安全镜头模板、生活化构图、停顿/留白、平均节奏、空间连续性，以及传统动画团队可采用性。

人工判断重点是这些设计是否真的服务人物、关系和信息，是否自然可演，而非词语是否齐全。实际画面中的眼高、视线、动作重量、接触、轴线、表情节奏、笑点和情绪感染力不能由 JSON 推断。

评分是本轮自定义 0–4 量尺，不冒充行业统一标准。N/A 必须有理由，不计分、不扣分；没用 POV/荷兰角不扣分，克制动作不强制五阶段齐全。没有真人评审/实际画面，就保留 UNREVIEWED / UNPROVEN。

质量表绑定方案版本与 JSON Pointer；修订后旧表失效。画面评测绑定真实本地图片/视频指纹，文本或占位文件不能当视频。自审、合成评分和不完整人工表不能标作真实人工通过。

## Failure Corpus 与 Skill 迭代

1. 人工填写低分问题/修改要求，或通过 `issue` 提交原话时，记录输入场景、全剧本、原方案/版本/QC、问题项、对应模块和消息来源。
2. 追加人工修改；尚未修改则 null / OPEN，不伪造修复。
3. 未完成段修改后回原 DIRECTOR_PLAN，重新 QC 并确认；已完成段建独立复评项目，保留原项目，复用既有资产决定及相同图片审阅，不继承方案确认。
4. 追加修改后的真实方案；只改 QC 标记/审核名字不算真实导演修订。完整性指纹及尾部锚点保留修改链路。
5. 默认是否需要新通用规则为 UNDECIDED。先判断旧规则是否已覆盖该问题，优先修执行。
6. 人工明确 YES 后，可提候选，必须有适用条件、反例、来源模块和跨案例复验证计划。固定镜头配额提案拒绝；候选不会自动写入 Skill 或原模块。
7. 复验证轮次只能使用真实完整人工表，合成运行/自评不得充数；缺类则 VALIDATING。即使 READY_FOR_HUMAN_DECISION，仍只是等待人决定，不能自动宣称传统动画等价或安装 Skill。
8. 以后人工明确要求迭代 Skill，再另做版本与回滚；**本轮没有创建/修改 Skill，也没有改变任何核心导演规则。**

当前正式 Corpus 无真实人工反馈，退化对照与临时测试不充当真实失败库。

## 验证结果与真实进度

- 新增 **50 项评测机制测试通过**：五类首段复用原 Runtime 的流程、合成确认隔离、N/A 无技巧配额、风险对照、人工表完整性/引用/旧版失效、假媒体拒绝、失败记录和截断检测、已完成段独立复评、候选规则不自动推广、冻结与完整回滚。
- 原 **107 项回归测试通过**，原始日志未覆盖，另存到 Phase 1.5 结果目录。
- **冻结的 92 个既有文件改动为 0**，11 个模块原文保持。
- 上述流程测试只用明确合成输入，临时目录内运行。五类 S01 的流程校验不代表真实用户确认；长对话仅 S01 的合成校验不代表全部 8 段已评完。
- **正式实战完成数 0/5**；真实导演确认 0、完整人工质量表 0、真实动画视频评测 0。全部正式项目等待资产决定，因此不生成 Prompt、不宣称 Phase 1.5 已实战验证通过。

原始证据：[50 项机制日志](/Users/ez/动画提示词agent/AnimationDirectorAgent_V1/quality_eval/results/evaluation_mechanism_tests.txt)、[107 项回归日志](/Users/ez/动画提示词agent/AnimationDirectorAgent_V1/quality_eval/results/engineered_regression_tests.txt)、[冻结校验](/Users/ez/动画提示词agent/AnimationDirectorAgent_V1/quality_eval/results/freeze_verification.txt)、[实际案例台账](/Users/ez/动画提示词agent/AnimationDirectorAgent_V1/quality_eval/results/real_case_ledger.json)、[文件改动审计](/Users/ez/动画提示词agent/AnimationDirectorAgent_V1/quality_eval/results/change_audit.json)。

`python -m quality_eval summary` 可刷新正式台账。自动分析、作者候选、自审和对照校准均不是独立人工导演评审。

## 下一步所需输入

本轮资产是否有现有图像，需要真实用户决定；这个事实尚未在原项目或本轮请求中明确。资产确认只确定来源，不确认导演设计。

收到资产决定后，继续原流程：实际看图（若有）→ 正式 Beat 地图 → 当前段设计/QC → 提交当前版本供用户确认 → 才生成结构化 Seedance Prompt。继续保持 `BGM=FORBIDDEN`，只允许对白、环境声和剧情必要 SFX；本阶段不提交任何平台 API。
