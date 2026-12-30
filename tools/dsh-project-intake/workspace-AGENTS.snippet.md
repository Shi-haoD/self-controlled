
## Self Controlled 项目交付（sc_project MCP）

若本会话已安装 `@local/self-controlled-project-intake` 并配置 `SC_PROJECT_TOKEN`，就有一个绑定好的 Self Controlled 项目。

- 开始整理项目文档/项目信息前，先调用 `mcp__sc_project__get_project_gaps`，确认这个项目要交哪些文档、还缺哪些信息。
- 产出可归档的正式文档后，调用 `mcp__sc_project__submit_project_document`（title、docType、filename，以及 contentText 或 contentBase64）。同标题+同类型再次提交是下一版本候选。
- 发现项目信息缺失或过时，调用 `mcp__sc_project__propose_project_info_update`，只提交有依据的字段变化并写 reason。
- 提交返回的 accepted/接收成功仅代表进入待确认收件箱；要对用户说“已提交，等待在项目文档收件箱确认”，不要声称已批准、已发布或已生效。
- 不提交密码、令牌、私有配置或未经允许的个人数据；仅使用当前项目证据。
- 如需要查状态，调用 `mcp__sc_project__get_submission_status`。
