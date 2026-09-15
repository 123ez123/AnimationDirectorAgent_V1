# Phase 1.5 独立导演质量评测

从工程项目根目录运行；无需改原 pyproject、安装入口或 11 个模块。

```bash
cd '/Users/ez/动画提示词agent/AnimationDirectorAgent_V1'
.venv/bin/python -m quality_eval cases
.venv/bin/python -m quality_eval verify-freeze
.venv/bin/python -m quality_eval status quiet
```

正式案例已准备到 `PROJECT_ASSET_DECISION`。只读冻结包与清单位于上一级 `releases/`；原交付包未覆盖。

## 资产决定与当前方案

收到真实用户“确认没有”后，才执行以下命令。`--source` 记录实际用户消息位置；它不是可由导演 Agent 编造的确认字段。

```bash
.venv/bin/python -m quality_eval missing quiet 阿遥 林叔 厨房 杯子 空椅子 Blocking style --text '确认没有' --source '实际用户资产决定消息'
.venv/bin/python -m quality_eval close-assets quiet
.venv/bin/python -m quality_eval stage-first-plan quiet
.venv/bin/python -m quality_eval plan quiet
```

首段方案通过原 QC 后才展示，人工评测模板和风险报告保存到 `runs/artifacts/案例/S01_v1/`。默认质量表全部 UNREVIEWED。

如果用户提供图片，用原 CLI 完成导入和实际审阅，存储目录指定为评测运行目录：

```bash
.venv/bin/python -m agent_core --store quality_eval/runs/runtime image eval_quiet 阿遥 '/实际图片绝对路径.png'
.venv/bin/python -m agent_core --store quality_eval/runs/runtime asset-info eval_quiet
.venv/bin/python -m agent_core --store quality_eval/runs/runtime review eval_quiet 阿遥 '/实际视觉审阅.json'
```

预编首段作者候选只适用于本轮全部模型生成约束；发现 AVAILABLE 图像时会拒绝直接套用。须实际看图后另作适配设计，用 `submit-plan` 提交，不能假装预编文字已理解图片。

## 真实确认与 Prompt

```bash
.venv/bin/python -m quality_eval approve quiet --text '确认' --revision 1 --source '实际用户确认该版本的消息'
.venv/bin/python -m quality_eval generate quiet
.venv/bin/python -m quality_eval next quiet
```

确认只作用于一个当前段，不确认其他案例、其他版本或后续段。资产决定不能当作导演方案确认。

长文戏 S01 完成后，下一段仍须 `check-assets`，接续上一结束状态，独立设计：

```bash
.venv/bin/python -m agent_core --store quality_eval/runs/runtime check-assets eval_dialogue
.venv/bin/python -m quality_eval submit-plan dialogue '/当前S02导演方案.json'
.venv/bin/python -m quality_eval qc dialogue
.venv/bin/python -m quality_eval plan dialogue
```

然后再由用户确认当前新段。

## 人工质量表

```bash
.venv/bin/python -m quality_eval review-template quiet --output '/新的质量评测模板.json'
.venv/bin/python -m quality_eval save-review '/人工填写的质量评测.json'
```

生成视频/Animatic 的复评可用 `--stage GENERATED_VIDEO --artifact '/本地视频.mp4'` 或 `--stage ANIMATIC --artifact '/本地分镜.png'`。模板输出目标必须是新文件。评分与 N/A 均要有具体依据；规范见 REVIEW_PROTOCOL.md。

人工表指出问题（分数 0–2 或明确 revision_request）时自动录入 Failure Corpus，保留反馈与人工修改，不自动改方案。实际 Corpus 初始为空，测试反馈保留在临时目录并自动清理。

## 失败案例与迭代

```bash
.venv/bin/python -m quality_eval issue quiet --criteria Q03 Q12 --feedback '实际人工反馈原话' --actor '实际审核者' --source '实际反馈消息'
.venv/bin/python -m quality_eval failure-change failure_具体ID --text '实际人工修改要求' --actor '实际审核者' --general-rule UNDECIDED
.venv/bin/python -m quality_eval submit-plan quiet '/修订方案.json' --change '实际人工修改要求'
.venv/bin/python -m quality_eval qc quiet
.venv/bin/python -m quality_eval failure-attach failure_具体ID quiet --actor '实际审核者'
.venv/bin/python -m quality_eval failures
```

已生成并完成的段不覆盖原输出。`revision-run failure_ID case_ID '/修订方案.json' --actor '实际审核者'` 会建独立复评项目，沿用已记录的同一资产决定/同内容图片审阅，保留原全剧本上下文，重走理解、资产、地图、当前方案和 QC，在 WAIT_USER_APPROVAL 停止。新版仍用原 CLI 的 `--store quality_eval/runs/runtime` 独立确认，不复制旧确认。

是否推广为通用规则，默认 UNDECIDED。先判断是原规则未执行，还是规则确有缺口；有原规则覆盖时优先修执行，不增加技巧配额。

明确需要研究规则时，人工将 `--general-rule YES` 记录到失败案例，再用 `propose-rule '/候选提案.json' --actor '实际审核者'`。候选必须包含适用条件、反例、目标模块和复验证案例；只成为 PROPOSED，不写 Skill、不改核心模块。

`validate-rule candidate_ID --reviews '/真实人工复评1.json' '/真实人工复评2.json' --actor '负责人' --counterexamples '实际反例判断'` 追加验证轮次。缺类、未完成评审、合成运行或自审不能充当真实稳定性证据。即使 READY_FOR_HUMAN_DECISION，也只代表可以讨论提案；没有自动推广或自动安装。

之后如人工明确决定迭代 Skill，再另开版本，保留适用条件、反例和回归案例，并保留 v1.0-engineered 回滚。本轮没有创建或修改 Skill。

## 回滚

```bash
.venv/bin/python -m quality_eval rollback '/尚不存在的新恢复目录'
```

校验冻结指纹后，解压完整 92 文件工程版。目标已存在就拒绝，不覆盖现有工程或任何交付包。

## 验证

```bash
.venv/bin/python -m unittest discover -s quality_tests -v
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m quality_eval verify-freeze
```

机制测试使用明确合成资产决定和确认，只在临时目录跑原 Runtime。它验证机制与门禁，不计为真实用户确认或导演艺术质量成绩。
