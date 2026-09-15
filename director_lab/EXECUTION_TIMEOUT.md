# 首轮艺术基线的执行修复

本轮只修复执行层。冻结版本、11个导演模块、原QC和Judge合同保持不变。

`execution_config.json`分别设置各阶段预算。DIRECTOR_PLAN为720秒；轻量资产与聚合阶段为30秒；QC为60秒。这里的预算适用于一次阶段调用，不是整个15例任务统一延时。

首次调用后最多自动重试2次。`QUALITY_FAIL`表示实际艺术否决；`INFRA_TIMEOUT`表示调用超时；`MODEL_ERROR`表示后端调用或模型响应合同失败；`HARNESS_ERROR`表示测试框架异常。基础设施重试耗尽后状态为`INFRA_FAIL`，分数保持空值，不能补零或进入规则学习。

真实smoke确认导演方案成功后，运行固定15例基线：

```sh
.venv/bin/python -m director_lab.baseline director_lab/workspaces/timeout_baseline
```

使用同一命令可恢复。固定输入、累计调用预算、每阶段输出及校验哈希保存在`baseline_round1`中。完成的剧本理解、资产登记、拆段和独立Judge初评不会重新调用；重试耗尽的阶段也不会因为resume获得新的自动重试次数。

`report.json`始终使用15例分母，分别报告有效评分、基础设施失败、失败阶段、重试和真实耗时。只有全部15例取得完整导演输出、QC与三份独立有效评分，才生成整轮艺术汇总。阶段耗时相加是工作耗时；并发时不等于整轮墙钟耗时。导入的旧检查点如没有原阶段计时，会明确标记历史耗时未知。

`calls`保存每次隔离子进程日志、阶段预算、实际进程耗时和首次输出时间，认证字段脱敏；这些宿主日志不提供给导演或Judge。导演上下文清单另存于`context_manifests`，保留当前阶段所需模块全文、完整当前剧本、当前段和必要连续性状态，不注入Judge评分或测试历史。

Skill Engineer本轮锁定。合成基准测试中的确认收据只用于独立实验状态链，不代表真实项目的用户批准。继续禁止BGM；不连接Seedance API、不提交视频，也不标记Release Candidate。
