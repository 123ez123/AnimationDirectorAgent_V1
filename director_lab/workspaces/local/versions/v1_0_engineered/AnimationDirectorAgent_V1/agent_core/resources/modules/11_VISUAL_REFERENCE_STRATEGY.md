# 11 — Visual Reference Strategy

## 原则

不同资产承担不同职责，不要让一张图同时承担所有控制任务。

## 推荐层级

### SCENE_OVERVIEW_BOARD
用途：
- 理解整个场景空间
- 人物站位
- 摄影机点位
- 轴线
- 主要道具位置

它适合做“总控图”，但不应作为所有镜头唯一参考。

### SCENE_MASTER_VIEWS
用途：
- 锁定门、窗、墙、桌、柜子等背景视觉
- 明确某个方向看过去背景长什么样

### CAMERA_MASTER_SHOTS
用途：
- Wide / OTS / CU / 3-shot 等母机位
- 锁定该机位下的人物位置、背景和构图关系

### CHARACTER / PROP / CREATURE REFERENCES
用途：
- 锁身份和语义
- 避免“一个圆到底是篮球还是足球”这类语义漂移

### STYLE REFERENCE / STYLE LoRA
用途：
- 锁色调、材质、光感、整体美术语言

## 生成时的职责划分

理想情况下：

`@机位/Blocking` → 空间真值

`@场景母图` → 背景真值

`@角色/道具资产` → 身份与语义真值

`@风格参考/LoRA` → 美术真值

如果某项用户确认无资产，再让模型生成；已有资产不得被模型自由重设计。
