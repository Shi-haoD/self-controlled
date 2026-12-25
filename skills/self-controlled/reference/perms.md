# 权限码（来自 `backend/app/core/perms.py` 的 PERMISSION_TREE）

后端用 `require_perm("模块.动作")` 校验；前端菜单/按钮按同一套 code 控制。

| 模块 | 名称 | 动作 | 权限码示例 |
| --- | --- | --- | --- |
| `work.daily` | 日常记录 | view、create、update、delete | `work.daily.view` `work.daily.create` `work.daily.update` `work.daily.delete` |
| `work.ledger` | \u5de5\u4f5c\u53f0\u8d26 | view、create、update、delete | `work.ledger.view` `work.ledger.create` `work.ledger.update` `work.ledger.delete` |
| `work.plan` | 年度计划 | view、create、update、delete | `work.plan.view` `work.plan.create` `work.plan.update` `work.plan.delete` |
| `work.issue` | 问题/Bug | view、create、update、delete | `work.issue.view` `work.issue.create` `work.issue.update` `work.issue.delete` |
| `work.study` | 学习记录 | view、create、update、delete | `work.study.view` `work.study.create` `work.study.update` `work.study.delete` |
| `work.stats` | 工作统计 | view | `work.stats.view` |
| `project.list` | 项目列表 | view、create、update、delete | `project.list.view` `project.list.create` `project.list.update` `project.list.delete` |
| `work.maintain` | 维护项目 | view、create、update、delete | `work.maintain.view` `work.maintain.create` `work.maintain.update` `work.maintain.delete` |
| `project.link` | 项目链接 | view、create、update、delete | `project.link.view` `project.link.create` `project.link.update` `project.link.delete` |
| `project.detail` | 项目信息 | view、create、update、delete | `project.detail.view` `project.detail.create` `project.detail.update` `project.detail.delete` |
| `project.config` | 项目配置 | view、manage | `project.config.view` `project.config.manage` |
| `report.board` | 数据看板 | view | `report.board.view` |
| `report.mindmap` | 思维导图 | view | `report.mindmap.view` |
| `report.tools` | AI 工具与 Skill | view、use | `report.tools.view` `report.tools.use` |
| `report.ai` | AI 报告 | view、generate | `report.ai.view` `report.ai.generate` |
| `report.prompt` | 提示词管理 | view、update | `report.prompt.view` `report.prompt.update` |
| `ai.automation` | 自动化 | view、update、run | `ai.automation.view` `ai.automation.update` `ai.automation.run` |
| `ai.chat` | AI 对话 | view、write、approve、web、memory、delegate、schedule | `ai.chat.view` `ai.chat.write` `ai.chat.approve` `ai.chat.web` `ai.chat.memory` `ai.chat.delegate` `ai.chat.schedule` |
| `ai.settings` | 配置与测试 | view、update | `ai.settings.view` `ai.settings.update` |
| `ai.manage` | AI 管理 | view、create、update、delete | `ai.manage.view` `ai.manage.create` `ai.manage.update` `ai.manage.delete` |
| `ai.console` | AI 控制台 | view | `ai.console.view` |
| `study.doc` | 学习资料 | view、create、update、delete | `study.doc.view` `study.doc.create` `study.doc.update` `study.doc.delete` |
| `study.frontend` | 前端 | view | `study.frontend.view` |
| `study.backend` | 后端 | view | `study.backend.view` |
| `study.bigdata` | 大数据 | view | `study.bigdata.view` |
| `study.ai` | AI | view | `study.ai.view` |
| `system.user` | 用户管理 | view、create、update、delete | `system.user.view` `system.user.create` `system.user.update` `system.user.delete` |
| `system.role` | 角色管理 | view、create、update、delete、assign | `system.role.view` `system.role.create` `system.role.update` `system.role.delete` `system.role.assign` |
| `system.menu` | 菜单管理 | view、create、update、delete | `system.menu.view` `system.menu.create` `system.menu.update` `system.menu.delete` |
| `system.dept` | 部门管理 | view、create、update、delete | `system.dept.view` `system.dept.create` `system.dept.update` `system.dept.delete` |
| `project.detail` | \u9879\u76ee\u4fe1\u606f\u77e5\u8bc6\u5e93 | view | `project.detail.view` |
| `demo.super` | \u7ba1\u7406\u5458\u4e13\u5c5e\u83dc\u5355 | view、manage | `demo.super.view` `demo.super.manage` |
| `custom.conn` | 数据连接 | view、create、update、delete、test | `custom.conn.view` `custom.conn.create` `custom.conn.update` `custom.conn.delete` `custom.conn.test` |
| `custom.screen` | 自定义大屏 | view、create、update、delete | `custom.screen.view` `custom.screen.create` `custom.screen.update` `custom.screen.delete` |
| `custom.report` | 自定义报表 | view、create、update、delete | `custom.report.view` `custom.report.create` `custom.report.update` `custom.report.delete` |
