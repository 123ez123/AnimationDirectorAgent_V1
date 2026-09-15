# 执行层超时修复与 Baseline Round 1 状态

停止时间：2026-09-13。停止原因：用户要求在超时修复阶段完成后停止完整15例艺术基线。

## 已验证的超时根因

原执行器对每次角色调用统一使用180秒。真实 Director Plan 的首次完整响应实际用了约189.8秒；启动后首次输出约0.02秒，主要等待在后端完成完整导演方案的区间。该调用输入约30,390 Token，输出约5,724 Token。现有日志不能进一步把后端推理、生成和网络拆开，因此没有把其中任何一项当成已证实根因。

## 真实阶段耗时（《空出来的椅子》 smoke）

| 阶段 | 累计秒数 | 说明 |
|---|---:|---|
| SCRIPT_ANALYSIS | 90.99 | 完成 |
| ASSET_GATE | 1.96 | 完成 |
| SEGMENTATION | 43.03 | 完成 |
| DIRECTOR_PLAN | 659.57 | 包含第1段有效方案及后续调用；第2段三次被额度拒绝 |
| QC | 1.38 | 第1段完成 |
| 三个 Judge / AGGREGATION | 0 | smoke 未完成，未评分 |

## 执行层修改

- 新增阶段预算：Director Plan 720秒；剧本理解180秒；拆段240秒；Judge 360秒；QC/聚合等轻量阶段独立预算。
- 记录九个阶段的真实耗时、尝试次数、重试次数及检查点复用情况。
- 失败严格区分 `QUALITY_FAIL`、`INFRA_TIMEOUT`、`MODEL_ERROR`、`HARNESS_ERROR`；基础设施失败不补零分、不进入 Skill Engineer。
- 自动重试最多两次；用户一次明确“继续”触发的人工续跑单独留档，未清除原三次失败记录。
- 已完成剧本理解、资产门和拆段时，恢复只从未完成阶段继续。
- Director 只读取当前任务需要的冻结导演材料与原输出合同；不读取 Judge rubric、评分、历史结果或测试框架。

冻结导演、11个模块、原 QC、Judge 标准均未修改。受保护文件哈希检查无变化。

## Smoke 与 Baseline

- Smoke：第1段 Director Plan 成功提交并通过原 QC；第2段连续三次出现 `usage_limit`，因此整个 smoke 为 `INFRA_FAIL/MODEL_ERROR`，没有 Judge 分数。
- Baseline 输入：Frozen 5、Exploration 5、Adversarial 5，已全部冻结，共15例。
- 有效艺术评分：0/15。前三个 Frozen 案例进入 Director Plan 后，因用户停止而标记 `CANCELLED_BY_USER`。
- 分母始终是15；没有静默跳过案例，也没有产生艺术平均分、质量提升结论或 Release Candidate。

## 当前阻塞

没有正在运行的子进程。完整艺术基线未完成，原因是用户要求停止；此前已观察到模型服务的 `usage_limit` 拒绝并完整留档。

相关记录：`execution_config.json`、`workspaces/timeout_baseline/`、`results/final_stage_execution_tests.txt`。
