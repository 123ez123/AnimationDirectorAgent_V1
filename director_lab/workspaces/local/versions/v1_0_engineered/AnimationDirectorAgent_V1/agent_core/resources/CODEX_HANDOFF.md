# 给 Codex 的继续开发指令

你将接手一个已经完成导演方法论与 V1 状态设计的 `AnimationDirectorAgent_V1`。不要重写核心导演规则，不要把它简化成普通 prompt workflow。先完整阅读：

1. `AGENT.md`
2. `modules/*.md`
3. `config/defaults.json`
4. `schemas/*.json`
5. `prompts/*.md`
6. `agent_core/*.py`
7. `tests/*.py`

## 核心产品目标

做一个可迁移、可多人复用的 AI 动画导演 Agent。它先理解完整剧本和资产，再按视频模型时长与戏剧 Beat 拆段；每次只处理一个 Segment；当前段先给导演设计稿，与用户确认后才生成结构化 Seedance 提示词。

最高目标是尽量消除 AI 味，使表演与摄影接近传统高质量商业动画生产。

## 绝对不能破坏的硬规则

1. 不允许一次性生成整集所有最终提示词。
2. 剧本理解后必须先走项目资产门。
3. 每段导演设计前必须检查本段资产。
4. 用户确认某项无资产后，状态写为 `MODEL_GENERATED`，后续不得重复索取。
5. 必须先 `DIRECTOR_PLAN` + `HUMAN_FEEL_QC`，再 `WAIT_USER_APPROVAL`。
6. 未获得用户确认，禁止进入 `GENERATE_SEEDANCE_PROMPT`。
7. 最终 Seedance Prompt 必须结构化，并区分：资产引用 / 模型生成项 / 空间锁定 / 表演 / 镜头时间轴 / Timing / 声音 / 禁止项。
8. 声音只允许台词、环境声、动作 SFX。**禁止 BGM / 配乐 / 背景音乐**，必须保留硬校验。
9. 不得把镜头丰富理解为随机添加 POV、荷兰角或大运镜；非常规镜头必须有情绪/关系/信息动机。
10. 传统动画工作流优先于“模型更容易生成什么”。

## 第一阶段工程任务

请在保持所有规则不变的前提下，完成：

### A. Agent Runtime
- 补齐 `agent_core`，实现项目状态持久化。
- 新建 `ProjectStore`：每个项目保存剧本、资产清单、段落表、当前状态、已确认段、用户修改记录。
- 所有状态转换必须经过显式校验。

### B. Asset Manager
- 支持图片资产登记。
- 支持 `AVAILABLE / MODEL_GENERATED / UNKNOWN / OPTIONAL`。
- 记录“用户已确认无资产”，确保永不重复询问。
- 资产至少支持 character / scene / prop / creature / vehicle / blocking / style / special_state。

### C. Segment Manager
- 保存 Segment ID、预计时长、戏剧目的、情绪曲线、所需资产、导演方案、确认状态、最终 Prompt。
- 默认支持 15s / 30s profile，可配置但不要修改导演逻辑。

### D. Director Plan Renderer
用 `prompts/director_plan_template.md` 输出清晰中文导演设计稿。

### E. Seedance Prompt Renderer
严格按 `prompts/seedance_prompt_template.md` 输出。
- Prompt 必须清楚、短句、分区、面向模型执行。
- 不要把导演解释混入 Prompt。
- 加入程序级检查：无 `BGM=FORBIDDEN` 就禁止输出。

### F. QC Engine
将 `modules/09_QC_CHECKLIST.md` 转成可执行/半结构化检查项。
至少能检查：
- 是否跳过用户确认门
- 是否 BGM 被禁止
- 是否重复索取已确认缺失资产
- 时长是否超过 profile
- 是否存在空导演动机字段

### G. CLI / Simple UI
先做极简，不要堆功能。
建议流程：
`新项目 → 输入/上传剧本 → 资产确认 → 段落地图 → 当前段导演方案 → 确认/修改 → Seedance Prompt → 下一段`

界面必须有明确主次：
- 当前只突出一个主要动作。
- 低频功能放二级菜单或折叠区。
- 不要一屏堆大量按钮和说明。

## 第二阶段（V1 稳定后再做）

- 图像资产视觉理解
- Blender / Blocking / Clay Render 对接
- 母场景 / 母机位管理
- Seedance API/平台适配器
- 自动回收生成结果并做 continuity review
- 分镜图/关键帧自动生成与审核

不要在第一阶段提前做复杂 API 接入，先把导演交互和状态机跑通。

## 测试要求

至少增加以下测试：

1. 未确认导演方案不能生成 Prompt。
2. 用户确认无资产后不能再次询问同资产。
3. 15s profile 不允许生成 >15s Segment Prompt。
4. 30s profile 不允许生成 >30s Segment Prompt。
5. Prompt 必须包含明确“禁止 BGM / 配乐 / 背景音乐”。
6. 导演方案必须先通过 QC。
7. 修改导演方案后状态应回到 `DIRECTOR_PLAN`，重新 QC。
8. 下一段不能继承错误的角色站位变化。

## 交付要求

完成后请输出：
- 目录结构
- 启动方式
- 测试结果
- 已完成 / 未完成项
- 任何你认为会改变导演逻辑的建议，必须先列出，不要擅自修改核心规则。
