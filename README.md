# Animation Director Agent V1

一个面向 AI 动画生产的“导演型 Agent”规范包。目标不是让 AI 自动堆镜头，而是尽可能复现传统高质量动画的导演、表演、摄影、场记与审核工作方式，降低成片的 AI 痕迹。

## North Star

> 用 AI 执行传统动画导演的方法，而不是让 AI 的生成习惯决定动画怎么拍。

最高目标：观众从表演、表情、肢体、摄影、构图、节奏、空间连续性与背景一致性上，尽可能看不出明显 AI 制作痕迹，与传统高质量动画制作的差距尽可能小。

## 核心工作流

1. 通读完整剧本，理解故事、人物关系、情绪曲线、喜剧/危险/转折 Beat。
2. 向用户索取项目资产；资产检查用于“防漏”，不是强制必须存在。
3. 用户确认某项“没有资产”后，标记为 `MODEL_GENERATED` 并继续，不得重复索取。
4. 依据戏剧 Beat + 当前视频模型时长上限拆分制作段，禁止机械按固定秒数切断完整戏剧动作。
5. 一次只处理当前制作段。
6. 进入当前段前再次检查本段资产；缺失则先询问，确认没有后放行。
7. 先输出当前段《导演设计稿 / 拍摄方案》，包括表演、表情、镜头主观性、构图、节奏、空间连续性与声音策略。
8. 进行“去 AI 味审核”。
9. **必须等待用户确认导演方案**。
10. 用户确认后，才生成该段结构化 Seedance 提示词。
11. 完成当前段后再进入下一段。

## 硬性约束

- 不允许一次性生成整集所有最终提示词。
- 不允许跳过资产确认。
- 不允许在用户确认导演方案前生成最终 Seedance 提示词。
- 不允许为了“镜头丰富”机械塞荷兰角、POV、极端机位；镜头必须有情绪、关系或信息动机。
- 不允许角色“谁说话谁动，其他人待机”。
- 不允许多人同时、整齐、同幅度反应。
- 不允许每句台词机械绑定一个动作。
- 不允许连续大量平视、居中、标准正反打。
- 不允许把站位、视线、轴线、空间连续性让渡给生成模型猜测。
- 最终视频提示词中 **禁止 BGM / 配乐 / 音乐**。仅允许台词、环境声、动作音效及明确要求的非音乐声音。

## 目录

- `AGENT.md`：总控规则与状态机。
- `modules/`：导演能力模块（含视觉参考/母机位策略）。
- `schemas/`：状态、资产、导演方案、最终提示词 JSON Schema。
- `config/defaults.json`：默认配置，可切换 15s/30s 模型限制。
- `prompts/`：标准输出模板。
- `agent_core/`：轻量可执行状态机与校验器。
- `tests/`：基础回归测试。
- `examples/`：完整示例。
- `CODEX_HANDOFF.md`：交给 Codex 继续工程化的指令。

## 推荐使用方式

V1 可以直接作为 Skill/Agent 规范包使用。主模型应先读取 `AGENT.md`，再按需加载对应模块。若接入程序化 Agent，则用 `agent_core/state_machine.py` 保存流程状态，避免跨段落时跳步骤或重复询问资产。

## 版本

V1.0.0

## 工程运行版 1.1.0

原 `AGENT.md`、全部 `modules/`、`CODEX_HANDOFF.md` 和 `config/defaults.json` 保持原文。工程层负责保存状态、检查门禁和转换已确认方案；剧本理解、Beat 拆分、表演及摄影设计由阅读完整规范的导演 Agent 或导演提供，未接入自动分析 API，也没有用固定秒数切剧本或自动拼默认镜头代替导演。

### 启动

已经在本项目目录准备好 `.venv`，可直接执行：

```bash
cd '/Users/ez/动画提示词agent/AnimationDirectorAgent_V1'
.venv/bin/python -m agent_core --help
.venv/bin/python -m agent_core rules
.venv/bin/python -m agent_core new my_project --profile 15
.venv/bin/python -m agent_core status my_project
```

迁移到其他 macOS / Linux 环境时：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

Python 最低 3.10。默认 15 / 30 秒；自定义时长须通过完整配置 JSON 声明正整数 profile。所有导演门禁配置禁止关闭。当前实际验证环境是 macOS、Python 3.10.11；文件锁使用 `fcntl`，Windows 尚不支持。

### 先看演示

```bash
.venv/bin/python tools/demo.py
```

该脚本仅创建新的合成示例项目 `demo`，在 `WAIT_USER_APPROVAL` 停止。它不会替用户确认，不会输出最终 Prompt。重复运行请用 `--project demo2`，避免覆盖旧项目。

阅读方案后，由用户单独执行：

```bash
.venv/bin/python -m agent_core approve demo --text '确认' --revision 1
.venv/bin/python -m agent_core generate demo
.venv/bin/python -m agent_core next demo
```

演示素材在 `examples/engineering_workflow/`，均为合成工程测试数据，不能当作真实视觉观察或成片质量结论。

### 正式项目的逐步操作

`--store` 是全局参数，放在命令前；默认保存到当前工作目录的 `projects/`。`status` 只突出当前主要动作，不展示未确认的最终内容。

```bash
.venv/bin/python -m agent_core script my_project '/绝对路径/完整剧本.txt'
.venv/bin/python -m agent_core understanding my_project '/绝对路径/导演理解.json'
.venv/bin/python -m agent_core assets my_project '/绝对路径/待确认资产.json'
```

资产声明需符合 `schemas/asset_manifest.schema.json`，先使用 `UNKNOWN / OPTIONAL`。已有图片与不存在的资产分别处理：

```bash
.venv/bin/python -m agent_core image my_project hero '/绝对路径/角色正面.png' '/绝对路径/角色侧面.png'
.venv/bin/python -m agent_core missing my_project dock --text '确认没有' --constraint '码头：护栏在背景，木箱右后；按人类尺度，既定商业动画风格生成。'
.venv/bin/python -m agent_core close-assets my_project
.venv/bin/python -m agent_core asset-info my_project
```

图片会复制到项目目录 `_images/项目ID/`，按内容指纹命名，避免下载目录中的原文件删除或更换破坏已确认方案。先实际打开这些图片，再按 `visual_review_template.json` 填写观察结果。`inspected_paths` 必须使用 `asset-info` 中的项目图片副本路径；所有多角度图片必须实际审阅。

```bash
.venv/bin/python -m agent_core review my_project hero '/绝对路径/角色视觉审阅.json'
.venv/bin/python -m agent_core finish-review my_project
.venv/bin/python -m agent_core segments my_project '/绝对路径/Beat段落地图.json'
.venv/bin/python -m agent_core check-assets my_project
.venv/bin/python -m agent_core submit-plan my_project '/绝对路径/当前导演方案.json'
.venv/bin/python -m agent_core qc my_project
.venv/bin/python -m agent_core plan my_project
```

QC 必须包含原清单全部 32 项的 `passed` 和具体 `evidence`；`qc_review_template.json` 默认全部未通过，真实项目必须按实际方案逐条审核。导演方案输入的 `qc_passed` 必须为 `false`，只有引擎可以写通过结果。QC 失败时先修正方案，不展示给用户，不进入确认。

```bash
.venv/bin/python -m agent_core approve my_project --text '就这样拍' --revision 1
.venv/bin/python -m agent_core generate my_project
.venv/bin/python -m agent_core next my_project
```

只有当前段能生成。进入下一段后，资产检查、方案、QC、用户确认全部重新执行。`prompt` 仅重读当前已生成的 Prompt，不生成任何未来段。JSON 结构保存在项目文件 `segments[].final_prompt`，其中保留完整已确认的导演信息；命令输出的是不超过 4,200 字符的 Seedance 提交版，只去除重复元数据和已由时间轴表达的结束快照，不改变确认、QC 或连续性真值。

### 修改与恢复

```bash
.venv/bin/python -m agent_core submit-plan my_project '/绝对路径/修改后的方案.json' --change '用户要求：眼神多停半拍'
.venv/bin/python -m agent_core qc my_project
```

修改后回到 `DIRECTOR_PLAN`，旧确认清除，方案版本加一，须重新 QC 并确认新版本。导演自己的修正使用 `--reason`；QC 失败后的自我修正可以自动记录为“QC 失败后的导演自我修正”，不会伪造用户修改记录。

素材发生变化时，先执行二级恢复操作：

```bash
.venv/bin/python -m agent_core reopen-assets my_project --reason '用户补发角色图，需要重新审阅'
```

它清除当前旧方案、QC 和确认并回到 `CHECK_SEGMENT_ASSETS`，然后登记图片、实际审阅、再次检查和设计。漏发的新资产可通过 `--add '/绝对路径/新增资产.json'` 声明，不能覆盖已确认无资产的决定。已完成段的资产快照与最终 Prompt 不会被下一段的新素材改写。

### 连续性与空间真值

`continuity.start / end` 保存角色位置、服装、视线、场景、道具、轴线与光线。`changes` 按时间记录镜头内变化，必须能回放出结束快照；未解释的瞬移、换装或道具变化会被拒绝。正常接戏时，下一段初始状态须等于上一已完成段结束状态。

原剧本明确切场或跳时间时，可用 `entry_changes` 逐项解释入口变化，必须引用当前段 `script_span` 中真实存在的剧本文字。程序验证引用存在和状态差异，是否确实能支撑切场仍由连续性 QC 审核；不能把任意一句剧本当作自由改站位的许可。

资产审阅阶段可用 `spatial-truth` 提交空间锁：Blocking 优先级 1、场景母图 2、用户文字 3。前两级必须来自实际审阅记录。`scope=initial` 锁指定段的初始状态（未指定段则只锁首段），允许后续镜头内有依据的走位；`scope=static` 锁稳定结构。跨场景锁应指定 `segment_id`。同级冲突拒绝自动取舍。

### 测试与安装包

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python tools/smoke_test.py
.venv/bin/python tools/bundle_resources.py --check
.venv/bin/python -m pip wheel . --no-deps --wheel-dir dist
.venv/bin/python tools/verify_install.py
```

修改规范、Schema 或模板后，打包前先执行 `tools/bundle_resources.py`。安装包携带完整导演规范，校验测试逐字确认副本与源码一致。

完整审查、架构和人工事项见 `ENGINEERING_REPORT.md`，测试原始记录见 `tests/latest_test_results.txt`。
