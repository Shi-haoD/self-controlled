---
name: self-controlled-project
description: Load when this workspace is bound to a Self Controlled project through the sc_project MCP tools; inspect project gaps and submit documents or information proposals to the pending inbox.
---

# Self Controlled 项目交付

先调用 `mcp__sc_project__get_project_gaps` 查看项目要求。产出文档后调用 `mcp__sc_project__submit_project_document`，信息缺口用 `mcp__sc_project__propose_project_info_update` 提交建议与依据。提交只进入 Self Controlled 的待确认收件箱，不代表已经发布；不要提交密钥或未授权数据。
