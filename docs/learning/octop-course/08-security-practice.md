# 08 安全与可观测性：把边界留给代码，把证据留给追踪

权限一旦缺失，模型会替它找理由；日志一旦失控，回答又会把秘密留在磁盘和云端。本章沿身份、工具守卫、脱敏、追踪与审计五条线，说明 Octop 能证明什么、不能证明什么，并给 Self 一个最小实验。

> 本章以 `octop-src` 为根读 `src/octop/`；运行时库简写 `octop_harness/` 指 `.venv/Lib/site-packages/octop_harness/`。主要依据 `api/middleware/jwt_auth.py`、`api/deps.py`、`infra/auth/tokens.py`、`middleware/tool_guard.py`、`agent.py`、`middleware/pii.py`、`observability/langfuse.py`、`settings/cls_observability.py` 与 `infra/db/repos/audit.py`。这是静态教学核对，不是渗透测试、合规认证或对所有数据流的审计。

## 1. 先把问题拆成“能做什么”和“留下了什么”

安全关心的核心问题是反事实：如果少了一道检查，谁能让系统做出原本不该发生的动作？可观测性关心的是过程证据：发生了什么、花了多少时间、用了哪个模型与工具、错误在哪里。两者会共享身份标识和请求上下文，却不能互相代替。日志即使完整，也不会阻止一次越权写入；权限即使严格，也无法告诉你上个月为何有大量重试。Octop 把这些机制分散在 HTTP 中间件、Harness 中间件、插件和观测后端，读源码时必须先确定每项机制属于哪一类。

| 关注点 | 要回答的问题 | 本章核对的位置 | 不能由此推导 |
| --- | --- | --- | --- |
| 身份与令牌 | 谁在调用，令牌能绑定何用户与用途？ | `api/middleware/jwt_auth.py`、`api/deps.py`、`infra/auth/tokens.py` | 身份合法就拥有全部权限 |
| 动作约束 | 工具调用前谁拦截、警告或暂停？ | `octop_harness/agent.py` 的中间件装配、`middleware/tool_guard.py`、`filesystem_guard` | 应用层守卫等于操作系统沙箱 |
| 数据保护 | 哪些正文、凭据或个人字段会被改写或删除？ | `middleware/pii.py`、`settings/cls_observability.py` | 一个开关能覆盖所有日志与导出 |
| 过程证据 | 如何回放调用、定位错误、统计用量？ | `observability/langfuse.py`、`observability/logging.py`、CLS 配置路由 | 有 trace 就能防篡改、能追回丢失数据 |
| 管理追溯 | 管理动作由谁对什么目标做出？ | `infra/db/repos/audit.py` | 审计表自动覆盖所有安全决定且不可删除 |

请先记住三条不变量。第一，身份不是授权：一个签名正确的令牌只说明它由持有密钥者签发，最终能操作哪些 Agent 或资源仍要由路由和领域权限判断。第二，检查要发生在副作用之前：如果文件已经写入、命令已经执行，再在流事件里写一句“已拦截”没有意义。第三，追踪记录也是数据面：它会把请求或工具结果发到另一个系统，配错范围就可能成为新的泄露面。后续各节都在检查这三条不变量由谁实现、在哪个条件下实现。

## 2. 谁在调用：JWT 证明身份，不授予一切

Octop 的 HTTP 鉴权不是每个路由自己解析令牌，而是先由 `api/middleware/jwt_auth.py:34-80` 安装一个全局中间件。它先调用 `enforce_agent_token_boundary(request, server)`，然后才对以 `/api/` 开头且不属于豁免表的请求提取令牌。令牌可以来自 `Authorization: Bearer ...`，也可以来自查询参数 `access_token`（`api/deps.py:135-144`）；验证成功后，中间件把用户写入 `request.state.octop_user`，再交给路由；响应阶段在满足滑动续期阈值时签发新令牌并放到响应头。错误由中间件直接返回 JSON，不经过 FastAPI 的普通异常处理链。

源码走读 1：`api/deps.py:94-111` 说明了 agent 令牌必须在所有路由上先过边界，连 JWT 豁免路由也不能拿 agent 令牌做别的事。

```python
def enforce_agent_token_boundary(request: Request, server: OctopServer) -> None:
    """Refuse an ``agent`` token outside its boundary, on every route.

    Runs before the JWT exemptions: sign-in and other public routes ignore the
    bearer token, so they would otherwise accept a request the agent boundary
    forbids.
    """
    raw = extract_raw_token(
        authorization=request.headers.get("authorization"),
        access_token=request.query_params.get("access_token"),
    )
    if not raw or server.services is None:
        return
    secret = server.services.secret_repo.get("jwt")
    if secret is None or signed_token_purpose(secret, raw) != PURPOSE_AGENT:
        return
    if not agent_request_allowed(request.method, request.url.path):
        raise OctopError(ErrorCode.FORBIDDEN, "not available to agents")
```

这段函数不是把 agent 令牌当普通访问令牌处理。`signed_token_purpose` 在签名可验证时读取用途；用途为 `agent` 却试图访问边界外的路径，就返回禁止。这样即使某个公开路由原本不需要登录，请求里夹带一个 agent 令牌也不能借它越界。注意它只处理“存在并能读出用途”的令牌；真正完整的普通用户鉴权仍在后面的 `authenticate_request` 与 `resolve_user_from_token`（`api/deps.py:160-206`）。

令牌究竟包含什么？`infra/auth/tokens.py:34-78` 定义 `sign_token`，至少有 `sub`、`uname`、`role`、`purpose`、`iat`、`exp`；`purpose` 必须在 access、mfa、reauth、agent 之中。普通访问令牌还带 `mfa_version` 与 `password_version`，agent 令牌带 `agent_id` 与一次性 `jti`，其常量 TTL 为 120 秒（`:22-25`）。验签之后，`resolve_user_from_token` 会把版本号与当前用户的 MFA、密码版本比较，不匹配即失效；它还要求用户仍存在且处于活动状态，并按用途区别接受范围。这比“只验过期时间”更细，是值得学习的撤销思路：不必等每个旧令牌自然过期，修改用户安全状态就能让它失效。

签名算法与密钥同样重要。`src/octop/infra/auth/tokens.py:78` 使用 HS256，`decode_token`（`:81-90`）用同一密钥验签；`src/octop/infra/server.py:940` 在服务启动时通过 `secret_repo.get_or_create("jwt", lambda: os.urandom(32))` 取得或创建密钥。HS256 是对称的，签发者与验证者掌握同一把钥匙；任何能读到该密钥的组件理论上都能冒充任意用户签发令牌。对单个受信任的 Octop 服务端，这把密钥保存在内部密钥存储可能足够；但它不应该被当作跨组织、跨不可信组件的通用信任方案。JWT 又只是签名而非加密，载荷可以被读取，不能把 API key、密码或其他秘密塞进声明里来“顺便传递”。

同样要谨慎的是共享的 provider key。模型适配层可以持有上游 API 凭据，那是 Octop 服务端对模型供应商的授权，不是终端用户身份；如果 Self 只有一个本地进程，替每个用户复制一套 JWT 并不自动增加安全，反而要管理令牌泄露、跨源请求和密钥保存。可迁移的是用途区分、过期、版本撤销与每次请求重新判定权限这些原则；是否采用 JWT、采用对称还是非对称、是否根本只需本机用户权限，应由 Self 的威胁模型决定。

## 3. 能动什么：先把守卫放回中间件链里看

只读工具守卫的类名容易误解。`octop_harness/agent.py:1717-1811` 才是判断“它是否处于生效位置”的现场：模型路由、会话头、技能过滤、工具错误处理先组成基础链；仅当 `cfg.tool_guard_enabled` 为真时，才追加 `ToolGuardMiddleware`，模式来自 `cfg.tool_guard_mode`。随后总是追加 `FilesystemGuardMiddleware`，但传给它的权限列表只有在 `cfg.permissions` 非空且后端支持执行时才会非空；文件捕获中间件紧跟其后，源码注释说明这是为了捕获守卫改写后的路径。`ModelRetryMiddleware`、PII 和媒体卸载也各有条件，不能看到类被 import 就认为它在该部署里启用了。

源码走读 2：`octop_harness/agent.py:1737-1761` 的注释和构造顺序表明，“总是有文件守卫”不等于“总有强权限规则”，且后续捕获看到的是守卫处理后的请求。

```python
# Filesystem tool boundary: always soften outside-root ValueError; apply
# deny rules only when permissions are set on an execution backend.
from octop_harness.middleware.filesystem_guard import FilesystemGuardMiddleware

fs_permissions = list(cfg.permissions) if cfg.permissions and spec_supports_execution(cfg.backend) else []
root_dir, _virtual = self._peek_backend_mount()
chain.append(
    FilesystemGuardMiddleware(
        fs_permissions,
        root_dir=root_dir,
        workspace_dir=(
            self._agent_visible_workspace_dir()
            if isinstance(getattr(self._backend, "sandbox_workspace_dir", None), str)
            else cfg.workspace_dir
        ),
        workspace=self._workspace,
        protect_user_memory=manual_documents_locked(
            memory_enabled=cfg.memory_enabled,
            policy=cfg.manual_document_policy,
        ),
    )
)
# Placed right after the guard so capture sees the guard's request
# rewrites (relative-path resolution, legacy Windows paths).
chain.append(self._file_capture)
```

接下来读真正的检查逻辑。`octop_harness/middleware/tool_guard.py:26-80` 把 `ToolGuardMiddleware` 描述为对高风险 shell 命令参数执行阻止、警告或暂停等待真人审批。它在 `awrap_tool_call` 里取工具名和参数，调用 `self._engine.guard(tool_name, params)`；没有发现就继续 `handler(request)`。若模式是 `require_approval` 且命中应当阻止的结果，就进入 `_await_approval`，后者调用 `interrupt(hitl_request)`（`:82-119`）。恢复后只认决定列表中 `type == "approve"` 的项才继续执行，其余返回带错误状态的工具消息。这个结构说明审批不是模型在回答里说“已同意”，而是对某个被中断调用的显式决定；至于上游如何构造它、如何绑定原请求，前文的 HITL 章节已经讲清，应由实现层保证而不能由提示词保证。

在普通 block 模式，护栏会产生错误工具消息而不是执行；在 warn 模式只记录告警并放行。不同模式的风险容忍度完全不同，所以读到配置时一定要连同 mode 一起记。即便处于 require_approval，这个中间件也只覆盖能够到达它钩子的工具调用，规则主要看传入参数；它并不把所有 shell 变成受限语言，也不阻止未被规则识别的风险。它是应用层的策略点，不是内核级强制访问控制。

文件、代码执行和提示内容的安全边界也应分层。`FilesystemGuardMiddleware` 注释及构造显示：没有权限规则时仍会“软化”根路径导致的 ValueError；有规则才在有执行语义的后端上应用拒绝。`ToolGuardMiddleware` 检查工具请求；更低的 Docker 沙箱或本地执行后端才决定进程能看见哪些文件。技能、专家模板和 MCP 工具描述可能是模型阅读的不可信文本，但文本里写“允许执行某命令”不构成授权；真正能力来自服务端注册的工具及后端。反过来，用户要求安装第三方插件要更警惕：`octop_harness/plugins/manifest.py:11-54` 与 `octop_harness/plugins/context.py:47-71` 的读法表明，`kind: hook` 会注册为进程内 `MiddlewareRegistration`，不是受隔离的 shell 脚本。安装就等于让该 Python 代码运行在宿主权限下。本快照没有给出对所有第三方插件的行为担保，因此“插件机制可扩展”不能翻译为“可以随意运行陌生脚本”。

数据脱敏是另一道独立开关。`octop_harness/agent.py:1782-1793` 只有在 `cfg.pii_enabled` 为真时才加入 `PIIMiddleware`，把 `detect_pii` 作为检测器，并按 `pii_surfaces` 决定作用于输入、输出还是工具结果。它不能自动保护数据库、工具日志和第三方 trace；必须先确认开关和三个 surface 的设置，再分别追存储与导出。`octop_harness/middleware/pii.py:1-37` 的模块说明还明确写道：这类内容会进入会话日志、trace 和下一轮模型上下文，因此才需要检测；它支持的格式包括若干供应商 API key、一些手机号与居民证件号，采用保守规则以防误伤哈希和 UUID，旧式十五位证件号并未覆盖。检测器可以帮你减少意外暴露，不能当作完整的数据防泄漏产品或对真实身份信息的法律判断。

## 4. 留下什么：日志、trace、脱敏与审计各走各的路

先看持久日志。`octop_harness/observability/logging.py:1-18` 的模块说明把运行时诊断日志定义为进程级职责：独立运行默认写到 `~/.octop-harness/logs/YYYY-MM-DD.log`，按日命名并在单文件超过上限时轮转；宿主已有日志文件时用 `use_host_logging` 让记录传播到 `octop.log`，避免包再开第二份文件。默认每次上限十兆、保留五份备份，格式带时间和 `[agent=<id>]`，并由 `logging_scope` 的上下文变量过滤。读事故时，日志可用于找异常与调用时间，但它可能包含异常文本或操作细节；`pii.py` 的动机段就警告工具输出里的钥匙可能被写进日志或 trace。因此不能把“脱敏中间件启用”推导成“日志里一定没有秘密”，也不能靠日志保留份数推导出合规删除。

再看 trace。`octop_harness/observability/langfuse.py:30-73` 的 `LangfuseTracer` 在配置有效时构造 Langfuse 的 `CallbackHandler`，返回给图调用链，由 `octop_harness/agent.py:1530-1540` 通过 `graph.with_config({"callbacks": ...})` 绑定。其 `enrich_request` 会把 `langfuse_user_id`、`langfuse_session_id`、`agent_id`、`source` 放进请求元数据，所以一条 trace 能把这些标识关联起来。这不是漏洞，反而是排障的价值；但匿名化的直觉不能停留于“没写全名”，用户或会话标识符也是可追踪数据，应限制能访问观测后台的人，并谨慎选择导出的字段。`flush()` 吞掉异常只说明收尾尽力，并不表示每个 span 都送达或已被保留。

Octop 管理面提供 Langfuse 与腾讯云 CLS 两类配置。`api/routers/observability.py:210-369` 的读写、测试和应用创建接口都注入 `require_permission("observability")`，也就是说拿到普通身份不等于可以改导出目的地。响应模型只回 `secret_key_set` 或 `secret_id_masked` 等提示字段，而不是原始密钥；请求体中 `secret_key`、`secret_id` 可省略以保留旧值（`:24-33`、`:76-103`）。这种“写时允许提交、读时只回是否已配置”的模式值得借鉴：界面需要确认配置存在，不一定需要回显凭据。另一方面，可写管理员当然能改导出端点；权限控制只能限制谁配置，不能替代对配置内容的审查。

`infra/agents/settings/cls_observability.py:53-71` 定义了一组 Langfuse 正文属性名，包括 observation/trace 的 input、output，以及输入输出值、prompt 与 completion 等。`_mask_langfuse_content`（`:561-570`）遍历 span，仅删除键属于该集合的属性；`_agent_genai_attributes`（`:573-620`）则把原属性换成一组 GenAI 指标，转录服务器、用户、Agent、模型、token 用量等白名单字段，再删除全部原属性。这里的细节决定了配置语义：该代码只在 Langfuse 访问类型且 `mask_content=True` 时安装第一种删除器；若访问类型是 Agent，会安装指标转换器。

```python
mask_fn = None
if validated_access == "Agent":
    mask_fn = _agent_genai_attributes
elif mask_content:
    mask_fn = _mask_langfuse_content
```

这段位于 `src/octop/infra/agents/settings/cls_observability.py:668-672` 的分支说明，`mask_content` 不是对所有路径的统一总开关。Langfuse 类型在未开启时会走无 mask 的导出路径，正文是否出现在属性里取决于上游 instrumentation；开启后也只清理列出的八个属性，不能保证自定义 metadata、错误字符串或附件不含敏感内容。Agent 类型的白名单转换不从正文生成指标，但指标转换本身仍需正确使用。`register_cls_langfuse_client`（`:623-683`）还把 OTLP exporter 超时设为五秒，并把鉴权头与 `topic_id` 发给导出端点；源码用 `os.environ.setdefault` 设置禁用媒体上传，意味着外部环境已设定即可覆盖这个默认值。做数据保护评审时，必须把“配置了哪个后端、哪个访问类型、mask 开关、环境变量”当作一组事实核对，不能只看一个布尔值。

最后是审计。`infra/db/repos/audit.py:14-79` 的 `AuditRow` 有 `ts`、`actor`、`action`、`target`、`payload`；`write` 向 `audit_log` 表插入一行，`system_event` 和 `admin_event` 使用特殊 actor 常量，`user_event` 记用户名；查询默认只取一百条，`delete_before`（`:109-113`）可按时间删除旧记录。它适合回答某管理动作何时发生、针对什么标识，但本章没有枚举所有调用点，也没有发现一项自动挂钩能保证每次授权、拒绝或审批都写入；`payload` 是自由字符串，是否包含敏感数据取决于调用者。因此它不应被描述成不可抵赖的完整审计系统，应是普通关系表里的一段可清理记录。

## 5. 读→改→测：一个不接模型的 PII 最小实验

下面是一个不调用模型、不联网的二次开发练习，用来把“读源码”变成可检验的行为。实验请放在临时副本或独立测试分支，不要直接改 `.venv` 里被 pip 管理的 `site-packages`；也不要用真实用户秘密作样本。先用源码自带安装环境试检测器本体，再做一个小改动验证你对匹配顺序的理解，最后补正反例。这个练习没有验证中间件在图中的实际调用，只要想验证“中间件是否启用”还得另做图级测试。

先读 `octop_harness/middleware/pii.py:93-134` 的正则表和 `:157-194` 的 `detect_pii`。正则按顺序匹配，同一 start 的命中由先到的键模式占用，`value` 命名组让通用 `api_key=` 规则只标记值而不是前面的提示文字。以文档中明确允许的 OpenAI 风格为蓝本，可以构造一个全由合成字符组成的示例。实测该安装快照里，输入 `"token " + "sk-" + "A"*24 + " end"` 返回一个 `type="openai"`、start 为 6、end 为 33、value 长度为 27 的字典；对没有赋值语境的十六进制串 `deadbeef` 重复四次则不报告。真正写测试时应断言边界、类型和长度，不要打印或保存包含真实秘密的原字符串。

```python
from octop_harness.middleware.pii import detect_pii

fake = "sk-" + "A" * 24                 # 合成的测试输入，不是真凭据
hits = detect_pii("token " + fake + " end")
assert len(hits) == 1
assert hits[0]["type"] == "openai"
assert (hits[0]["start"], hits[0]["end"]) == (6, 33)
assert hits[0]["value"] == fake
assert detect_pii("deadbeef" * 8) == []
```

然后做最小修改：在副本的 `_PATTERNS` 元组里、个人号码规则之前加入一个仅用于试验的前缀，例如 `("local_demo_prefix", re.compile(r"\bdemo_[A-Za-z0-9]{16,}\b"))`，并为 `"demo_" + "B"*16` 写正向断言，为没有前缀的普通串写反向断言。不要顺便放宽通用键规则的量词，那会让更多正常的哈希与随机标识被误脱敏。若前缀恰好与已有键坐标重叠，还应验证返回的第一个标签符合你期望的优先级；顺序既是性能安排，也是行为约定。最后用该环境的测试运行器跑单元测试，再恢复副本；没有这一步，改动只是文本，不知道是否破坏原有行为。

这个实验给我们的训练不是“记住一个正则”，而是三个验证习惯：第一，检测器返回的是区间，不等同于中间件已经完成遮盖；第二，最小改动要配正向和负向用例，避免用提高召回率换来大量误报；第三，单元测试通过只证明检测器函数在这个输入上符合断言，不证明导出器、日志或数据库都完成了脱敏。要做更完整的验收，还需分别断言 PII surface 配置、CLS 的 mask 分支以及真实记录落点，而本章没有执行这些服务级实验。

## 6. 常见误区与边界清单

| 表面现象 | 实际含义 | 应补的核对 |
| --- | --- | --- |
| “令牌验签通过，所以能做任何事” | 验证通过只解决调用者身份与用途等声明 | 查该路由的用户与资源归属校验、权限依赖 |
| “有 FilesystemGuard 和 ToolGuard，所以已隔离” | 应用层规则与审批不等于内核或容器隔离 | 查具体后端、权限列表、规则范围和实际执行位置 |
| “启用了 PII，所以全文都安全” | 只在开启的 surface 上处理支持的模式 | 查图配置、检测器覆盖范围、存储与导出另走的路径 |
| “CLS 开了 mask_content 就没有正文” | 只删特定 Langfuse 属性；Agent 类型另有转换分支 | 查 access_type、后端、自定义属性与失败日志 |
| “有 audit_log，所以全部可追责” | 仓库只证明有写入接口与可删除查询 | 枚举调用点、权限与保留策略，检查 payload 内容 |
| “hook 是脚本却不会有多大权限” | 本快照注册为宿主 Python 中间件 | 只装载可信代码；没有隔离保证前不要多租户开放 |
| “trace 是观测，不会成为泄漏面” | 追踪标识与正文可能被发往外部后端 | 做字段最小化、访问控制、保留期与导出协议审查 |

还有两个常被忽略的时间差。第一，权限检查与侧作用之间总有一个短窗口；例如模型看到工具目录后，管理员可能在下一轮禁用它，因此每回合过滤器仍须重新作用于当前可用集合，不能用一份永久提示缓存代替。第二，异步捕获与归档让动作完成后仍有副本继续流动，例如记忆捕获或 trace 导出可能晚于回答；撤销要先找到这些副本和开关，而不是只删对话表。源码里条件式的中间件装配和多样的持久化入口，正是在提醒我们：安全边界不是一个叫“安全”的函数，而是一组发生时机和所有权各不相同的约束之并集。

## 7. 给 Self：借机制，不照搬整套安全外壳

旧导读把 Self 的当前定位写得很明确：它暂不承担任意代码执行、向量检索、长期记忆和多租户，是更适合小边界的助手，并已有原生工具循环、审批、租约与栈式回滚（`../ai-open-source/octop.md:334`、`:349-353`）。所以对 Octop 的学习目标不是复制整套认证服务与观测云，而是挑出能在较小威胁模型下站得住的原则。以下建议是基于该导读与本章源码的工程判断，不是对 Self 现有实现的逐文件验证。

先谈 JWT。如果你的部署确实需要远程 HTTP 控制面，可以借鉴三件事：给每种令牌写明 purpose；给敏感状态变更加版本，使旧令牌在密码或 MFA 变化后失效；在公开路由豁免前也先判断危险用途。但不要因为 Octop 用了 JWT 就把同样的 HS256 和同一个长期 `jwt` 密钥照搬到本地 Self。若没有真正的远程多用户入口，引入一套自签令牌可能只是增加把密钥写进客户端或配置文件的理由。若未来确有浏览器入口，应明确谁可能拿到令牌、如何同源防跨站请求、如何退出与轮换，并让“验签通过”之后的每步仍做资源范围判断；不要只在提示词里写“你不可以访问别的项目”。

再谈共享 key。Octop 用一把数据库密钥给多种用途的令牌签名，依靠用途字段与用户版本校验缩小滥用空间。这种结构在单一受信服务里简单有效，却不是“各组件互不信任”的方案；任何握有 sym key 的插件、前端或合作服务都能生成合法签名。Self 更应保持密钥的按用途、按安装分离，不把模型供应商 key 写进技能、专家文本或 trace 元数据；需要用户填写时，明文只出现在受保护输入，展示只给掩码或“已设置”，不要为了调试方便把它整体回显。这里的“共享”也包括开发默认值：全团队共用一个固定的测试 key 或签名 secret，容易随副本、日志和仓库扩散；应以独立测试身份运行，并确保关闭或轮换。

最后谈任意脚本。Octop 的 Python 插件是应用扩展点，而不是可安全接收陌生代码的市场；`kind: hook` 只是在宿主中注册中间件、安装即获得该进程能力。Self 若坚持不做任意代码执行，就不应为了“像 Octop 一样可扩展”引入任意 shell、自动执行技能目录内脚本或无需确认的远程插件。可借形式化、受限的声明式扩展，例如仅允许服务端注册的观察者回传结构化事件、仅在固定扩展点把内容送入已有脱敏器；一旦要运行第三方脚本，就应作为新的高危能力单独设计隔离、权限声明、来源验证、资源限制与用户明确同意，而不是假装 `manifest.json` 一行 `hook` 就解决了信任。

真正优先迁移的是三条硬规矩：服务端对每次工具调用重新判权，专家或技能里的声明只能建议而不能授权；脱敏尽量在写入会话、记忆和导出之前完成，并分别记录各 sink 的策略，而不是加在最外层日志上；观测默认从运行 ID 与结构化计数开始，正文导出显式 opt-in、独立权限并可关闭。然后把第三点落成最小验收：一个带运行 ID 的普通回合可看到模型、耗时和工具的元数据；开启 PII 后工具输出里的合成密钥在测试面上不可见；关闭导出后没有新增外部请求。用可观察的断言代替“已从文档看过”，才符合读完源码后的二次开发顺序。

## 本章自检

<details>
<summary>1. JWT 验签通过为什么仍不足以证明某次管理动作合法？本快照的 agent 令牌特殊在哪？</summary>

验签说明令牌完整、由持有密钥者签发，但还需检查 purpose、过期时间、用户是否存在、MFA 与密码版本、以及路由权限和资源归属。agent 令牌以 PURPOSE_AGENT 标识，TTL 常量是 120 秒；`enforce_agent_token_boundary` 在任何路由豁免前先限制它不能越出 agent 允许的路径（`api/deps.py:94-111`，`infra/auth/tokens.py:22-25`）。
</details>

<details>
<summary>2. `ToolGuardMiddleware` 的 `require_approval` 与 `block` 模式下命中后发生什么？它能否替代沙箱？</summary>

在 `require_approval` 分支进入 `_await_approval`，调用 `interrupt(hitl_request)`，恢复后只有批准才执行；block 模式返回错误 ToolMessage，不调用下游 handler，warn 则记录告警后放行。它检查工具名和参数、属于应用层策略，不负责 OS 进程或文件系统隔离；实际隔离取决于执行后端（`octop_harness/middleware/tool_guard.py:42-80`、`:82-119`，`octop_harness/agent.py:1737-1761`）。
</details>

<details>
<summary>3. CLS 的 `mask_content=True` 和 `access_type="Agent"` 为什么不能说成同一件事？</summary>

`register_cls_langfuse_client` 先检查 access_type：Agent 选 `_agent_genai_attributes`，把属性转成白名单 GenAI 指标并删原属性；否则才在 mask_content 为真时选 `_mask_langfuse_content`，仅删除列出的八个正文属性。两条路径的限制不同，且自定义属性或错误文本不在这组删除名单内（`src/octop/infra/agents/settings/cls_observability.py:53-71`、`:561-620`、`:668-672`）。
</details>

<details>
<summary>4. PII 检测器返回命中，是否意味着所有日志和 trace 里的该内容都会自动消失？</summary>

不意味着。`detect_pii` 只返回 type/value/start/end；只有 `cfg.pii_enabled` 时才把 PIIMiddleware 加入链，而且按 `pii_surfaces` 只覆盖 input、output、tool_results 中被勾选的 surface（`octop_harness/agent.py:1782-1793`）。日志文件、数据库、Langfuse/CLS 导出各有独立路径与配置；例如 CLS 的 mask_content 只处理特定属性。
</details>

<details>
<summary>5. 为什么不能把 Octop 的全局 JWT 密钥、provider key 或 hook 插件原样复制到 Self？</summary>

HS256 的签发与验证共用对称密钥，泄露即可伪造任何用户；多组件共享还会扩大爆炸半径。provider key 是调用上游模型的凭据，不是用户身份，不能放进技能文本或日志。第三方 Python hook 在宿主进程有正常权限，不是可信沙箱；Self 若定位不做任意代码执行，应保留声明式扩展或为运行不可信代码另行设计隔离与同意。可迁移的是 purpose、版本撤销、每次调用重新判权与数据最小化等机制。
</details>

## 延伸阅读

- `src/octop/api/middleware/jwt_auth.py:34-80`、`src/octop/api/deps.py:94-206`、`src/octop/infra/auth/tokens.py:22-90`：从入口中间件追到签发、验签、版本撤销与路径边界，注意 HS256 是共享密钥而非非对称签名。
- `octop_harness/agent.py:1717-1811`、`octop_harness/middleware/tool_guard.py:26-119`、`octop_harness/middleware/filesystem_guard.py`：把守卫是否启用、模式与顺序一起读，不要只看类名；再回看[第 05 章](05-runtime-middleware.md)。
- `octop_harness/middleware/pii.py:1-37`、`:93-194`：看检测器支持与刻意不支持的格式，区分“标记区间”与“中间件已遮盖”；同时对照[第 07 章](07-files-storage.md)看正文副本会落到哪里。
- `src/octop/infra/agents/settings/cls_observability.py:53-71`、`:561-683` 与 `src/octop/api/routers/observability.py:16-103`：逐项核对导出分支、mask、鉴权头与响应掩码，再读 `octop_harness/observability/logging.py:1-18`、`:126-183` 区分诊断日志。
- `src/octop/infra/db/repos/audit.py:14-113`、`octop_harness/observability/langfuse.py:30-73`：分别看可查询的关系审计表与图级 trace 回调；两者都不是不可篡改账本。
- 回看[旧总览第 12 节](../ai-open-source/octop.md)（该文件 `:332` 起）关于 Self 的迁移取舍，把“概念可借”与“整套运行环境照搬”分开。
