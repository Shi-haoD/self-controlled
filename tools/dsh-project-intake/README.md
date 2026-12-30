# Self Controlled × DeepSeek Harness 项目文档投递

把另一个 DeepSeek Harness（DSH）工作区绑定到 Self Controlled 的一个项目，让该工作区里的 AI 能读取项目资料缺口，并把产出的文档或项目信息修改建议送到 Self Controlled 的**待确认收件箱**。

> 提交不会直接发布。只有项目负责人在 Self Controlled 的 `/project/intake` 页面确认后，文档才会进入正式版本，信息建议才会写回项目并留下可回滚的修订。

## 组成

- `bundle/`：可直接安装到 DSH 的纯配置 bundle。它只注册现有的 `@deepseek-ai/dsh-mcp-client`，指向 `/api/v1/project-intake/mcp`，命名空间为 `sc_project`。**不需要开发自定义 DSH Host 插件。**
- `workspace-AGENTS.snippet.md`：建议追加到绑定工作区 `AGENTS.md` 的规则，让 AI 在合适的任务结束时主动检查并投递。
- `workspace-skill/SKILL.md`：可选的 DSH 工作区技能，描述同一套交付流程。
- `bundle/cordis.patch.yml`：只含端点、认证头模板和超时；明文令牌不入库。

## 为什么 MCP 之外还需要这条工作区指令

MCP 只提供工具，不会“每轮自动运行”。`AGENTS.md` 让模型知道在什么时候应该调 `get_project_gaps`，以及提交后只能说“已进入待确认收件箱”。这个版本用纯配置 bundle + 工作区规则达到半自动；没有监听每轮结束的强制钩子。若以后要求程序强制核对交付产物，再考虑单独的 DSH 事件插件。

## 1. 在 Self Controlled 建立项目连接

1. 管理员进入 Self Controlled → 项目管理 → **文档收件箱**（`/project/intake`），或在项目信息知识库点击「文档收件箱」。
2. 选择目标项目，设置团队要求的文档类型、必须补齐的信息字段、允许的扩展名和单文件大小。
3. 「连接密钥」中新建连接（一连接对应一个项目），立即复制只显示一次的项目连接密钥。它只允许该项目的四个投递工具，不是管理员 JWT，也不能访问其他项目。
4. 在「收件箱」逐条查看提交，接受、拒绝，或回滚已应用的项目信息修订。

## 2. 把密钥放进 DSH 凭据库

令牌只保存到 DSH 本地凭据，不写进 bundle、配置文件、提示词、聊天或 Git。

编辑当前 DSH profile 使用的 `.credentials.yaml`（本机桌面版是 `~/.dsh/.credentials.yaml`），在已有 `refs` 映射下新增：

```yaml
refs:
  SC_PROJECT_TOKEN: '<粘贴项目连接密钥原文，不带 Bearer 前缀>'
```

保留文件里已有的所有其他凭据。`cordis.patch.yml` 只引用 `${credential:SC_PROJECT_TOKEN}`，安装时启用 `expandTemplates`，由 MCP client 在运行时解析并把解析出的值从错误信息中脱敏。

这里按默认的生产端点 `http://self.liushihao.top` 配置；项目密钥在受信网络上经 HTTP 发送。若站点换成 HTTPS，同步修改 `bundle/cordis.patch.yml` 的 `url`。

## 3. 安装 bundle

在 DSH 插件管理中安装本目录中的 `bundle`（本地目录/本地 bundle），或让 AI 用 `plugin_manager` 的 `install_bundle` 指向此绝对路径。安装后即可在已配置的 profile 下看到以下工具（新会话最可靠）：

- `mcp__sc_project__get_project_gaps`：读取本项目当前缺口、要求、已有文档与有效项目信息。
- `mcp__sc_project__submit_project_document`：提交 Markdown/文本/Office/PDF 等内容；同标题+类型再提交会进入新版本候选。
- `mcp__sc_project__propose_project_info_update`：提交字段级修改建议和理由；页面确认前不改项目信息。
- `mcp__sc_project__get_submission_status`：查询自己投递的状态（待确认/已接受/已拒绝）。

多个项目请使用不同 `serverName`/凭据引用（或不同 profile），因为一份凭据只绑定一个项目。

## 4. 给工作区 AI 使用规则

把 `workspace-AGENTS.snippet.md` 的内容追加到目标工作区 `AGENTS.md`，也可以复制 `workspace-skill/` 到工作区的 `.dsh/skills/self-controlled-project/`。改动通常需要新会话或重新载入工作区规则。规则要点：

- 编辑或汇报项目成果前先 `get_project_gaps`；
- 只根据本项目证据写文档，不提交密钥、私有环境或未授权文件；
- 投递后用“已提交、待确认”描述，不能声称已发布；
- 项目信息有缺口时提出字段修改建议和理由，不直接承诺“已经改好”。

## 5. 验证连接

在 DSH 新会话中问：“读取我绑定的 Self Controlled 项目缺口”，看到真实项目和缺口即可。然后在 DSH 里让它投递一份文档；回到 `/project/intake` → 收件箱，应看到待确认项、内容预览和返回结果。接受后正式文档列表出现第 1 版，并可下载；拒绝不会进入正式列表。

## 安全边界

- 令牌是项目级 `scprj_` 密钥，仅 `/api/v1/project-intake/mcp` 接受；普通管理 API 不接受它。
- MCP 工具只绑定该令牌的项目，不能选择别的项目；它不暴露管理员操作、审批或任意 SQL。
- 创建/轮换后的明文只返回一次，数据库只留哈希。可在页面停用、轮换，删除连接即失效。
- 收件箱在管理员确认前不进入正式项目文档/项目信息；信息修订有原值/新值摘要和受限的回滚。
- 这条连接不读取电脑文件，只有工作区中的 AI 使用工具提交的内容才会离开本机。
