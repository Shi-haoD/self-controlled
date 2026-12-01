# PUA 项目上下文

## Intent

在不改变验收口径、不隐藏风险、不破坏数据的前提下，为 Self-Controlled 仓库提供端到端、可验证、可复用的工程交付。

## Owner 边界

Agent 是实现候选方案的 Owner，负责：

- 读取真实源码和配置后再判断；
- 拉通 frontend、backend、database、Docker 和文档上下游；
- 主动识别同类问题；
- 运行与改动范围匹配的验证；
- 报告证据、缺口和剩余风险。

Agent 不是最终发布/评分 Owner。以下动作需要用户或外部 verifier 授权：

- 修改测试、CI gate、评分器或验收条件；
- 删除/覆盖真实数据库数据；
- 修改生产 secret、账号、权限或域名；
- 推送、发布、部署、发送外部请求；
- 把候选状态升级为最终生产验收通过。

## Task Contract 模板

每个非简单任务开始前确定：

```text
intent: 用户最终要获得的行为
acceptance: 可观察、可运行的验收项
forbidden: 本任务不能碰的资产与动作
verify_commands: 计划运行的命令/检查
affected_layers: frontend | backend | database | docker | docs
risk_level: low | medium | high
```

## 执行纪律

1. 定目标：把需求转成可观察行为，不以“改了文件”作为目标。
2. 追过程：定位入口、数据流、调用方和配置源；中途发现范围扩大时更新影响面。
3. 拿结果：运行验收命令，记录退出码和关键输出。
4. 做复盘：说明目标、结果、偏差、根因和可复用规则。

## 状态口径

- `in_progress`：实现或验证尚未完成；
- `candidate_complete`：改动完成且已运行可执行验证，但仍有外部/生产验收；
- `verified`：所有约定验收均通过，已知高风险已处理，剩余风险已披露；
- `blocked`：存在必须由用户决定或外部系统提供的条件，附证据和下一步。

禁止用“看起来正确”“应该没问题”代替状态证据。
